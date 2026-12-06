"""Tests for glitchygames/fonts/shaping.py: drawing a whole line with pygame.font's shaping."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pygame.font
import pytest

from glitchygames.engine_context import current_context
from glitchygames.fonts.capabilities import FrontEndCapabilities
from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.fonts.scripts import RIGHT_TO_LEFT_SCRIPTS, SCRIPT_RANGES, SHAPED_SCRIPTS
from glitchygames.fonts.shaping import (
    SHAPED_FONTS_SLOT,
    line_runs,
    needs_shaping,
    render_shaped_line,
    shaped_font,
)
from tests.fonts.font_fixtures import fixture_font_path

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture

ARABIC_WORD = 'سلام'
WHITE = (255, 255, 255)
POINT_SIZE = 32


@pytest.fixture(autouse=True)
def pygame_font_ready() -> None:
    """Make sure pygame.font is initialized."""
    pygame.font.init()


@pytest.fixture
def shaping_build(mocker: MockerFixture) -> None:
    """Make capabilities say the build shapes text."""
    mocker.patch(
        'glitchygames.fonts.shaping.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=True, shapes_text=True),
    )


def _plain_render(*, font_file: Path | None, text: str) -> pygame.Surface:
    """Render a line unshaped, antialiased, with a fresh font."""
    font = pygame.font.Font(font_file, POINT_SIZE)
    return font.render(text, antialias=True, color=WHITE)


def _plain_render_no_antialias(*, font_file: Path | None, text: str) -> pygame.Surface:
    """Render a line unshaped, not antialiased, with a fresh font."""
    return pygame.font.Font(font_file, POINT_SIZE).render(text, antialias=False, color=WHITE)


def _alpha_values(*, surface: pygame.Surface) -> set[int]:
    """Give the distinct alpha values of a surface's pixels."""
    converted = surface.convert_alpha()
    return {
        converted.get_at((x, y)).a
        for x in range(converted.get_width())
        for y in range(converted.get_height())
    }


@pytest.mark.parametrize('text', ['Hello', ''])
def test_needs_shaping_is_false_for_latin(shaping_build: None, text: str):
    """Latin and empty lines stay on the site's own render."""
    assert needs_shaping(text=text) is False


@pytest.mark.parametrize('text', [ARABIC_WORD, 'क्ष', 'สวัสดี', 'שלום', 'Hi سلام'])
def test_needs_shaping_is_true_for_shaping_and_right_to_left_scripts(
    shaping_build: None, text: str
):
    """Arabic, Devanagari, Thai and Hebrew (direction only) take the shaping path."""
    assert needs_shaping(text=text) is True


@pytest.mark.parametrize('text', ['Hello', ARABIC_WORD, 'क्ष', 'สวัสดี', 'שלום'])
def test_needs_shaping_is_false_when_the_build_does_not_shape(mocker: MockerFixture, text: str):
    """A build whose probe says no never takes the shaping path."""
    mocker.patch(
        'glitchygames.fonts.shaping.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=True, shapes_text=False),
    )
    assert needs_shaping(text=text) is False


def _every_ranged_character() -> list[tuple[str, str]]:
    """Give every character of every SCRIPT_RANGES range with its script."""
    return [
        (chr(code_point), script)
        for script, ranges in SCRIPT_RANGES.items()
        for first, last in ranges
        for code_point in range(first, last + 1)
    ]


def test_needs_shaping_agrees_with_the_script_of_every_ranged_character(shaping_build: None):
    """A ranged character takes the shaping path exactly when its script is shaped or RTL.

    Checked alone and inside a Latin line, for every code point of every SCRIPT_RANGES range.
    """
    disagreeing = [
        (hex(ord(character)), script)
        for character, script in _every_ranged_character()
        for text in (character, f'Hi {character} there')
        if needs_shaping(text=text) != (script in SHAPED_SCRIPTS or script in RIGHT_TO_LEFT_SCRIPTS)
    ]
    assert disagreeing == []


def test_no_ranged_character_needs_shaping_when_the_build_does_not_shape(mocker: MockerFixture):
    """With the probe saying no, no character of any script takes the shaping path."""
    mocker.patch(
        'glitchygames.fonts.shaping.front_end_capabilities',
        return_value=FrontEndCapabilities(loads_woff2=True, shapes_text=False),
    )
    assert not any(needs_shaping(text=character) for character, _ in _every_ranged_character())


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        (ARABIC_WORD, pygame.DIRECTION_RTL),
        ('سلام 42!', pygame.DIRECTION_RTL),
        ('שלום', pygame.DIRECTION_RTL),
        ('Hi سلام', pygame.DIRECTION_LTR),
        ('abc', pygame.DIRECTION_LTR),
        ('', pygame.DIRECTION_LTR),
        ('42 !', pygame.DIRECTION_LTR),
        ('क्ष', pygame.DIRECTION_LTR),
    ],
)
def test_runs_are_laid_out_in_the_line_direction(text: str, expected: int):
    """A line is right to left only when every letter is from a right-to-left script.

    Its runs, read left to right as drawn, are in reading order for a left-to-right line and in
    reverse for a right-to-left one.
    """
    runs = [run.text for run in line_runs(text=text)]

    laid_out = runs if expected == pygame.DIRECTION_LTR else list(reversed(runs))
    assert ''.join(laid_out) == text


def test_arabic_renders_joined_so_narrower_than_unshaped(shaping_build: None):
    """The shaped render joins the letters, so it is narrower than the unshaped one."""
    font_file = fixture_font_path(font_id='noto-sans-arabic-regular')

    shaped = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text=ARABIC_WORD, color=WHITE, antialias=True
    ).surface
    unshaped = _plain_render(font_file=font_file, text=ARABIC_WORD)

    assert shaped.get_width() < unshaped.get_width()


def test_devanagari_conjunct_differs_from_unshaped(shaping_build: None):
    """A conjunct renders differently shaped than unshaped."""
    font_file = fixture_font_path(font_id='noto-sans-devanagari-regular')

    shaped = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text='क्ष', color=WHITE, antialias=True
    ).surface
    unshaped = _plain_render(font_file=font_file, text='क्ष')

    assert shaped.get_size() != unshaped.get_size() or pygame.image.tobytes(
        shaped, 'RGBA'
    ) != pygame.image.tobytes(unshaped, 'RGBA')


@pytest.mark.parametrize(
    ('font_id', 'text'),
    [('noto-sans-thai-regular', 'สวัสดี'), ('noto-sans-hebrew-regular', 'שלום')],
)
def test_thai_and_hebrew_render_without_error(shaping_build: None, font_id: str, text: str):
    """The other two scripts draw a non-empty surface."""
    surface = render_shaped_line(
        font_file=fixture_font_path(font_id=font_id),
        point_size=POINT_SIZE,
        text=text,
        color=WHITE,
        antialias=True,
    ).surface

    assert surface.get_width() > 0


def test_same_file_and_size_reuse_one_font_object(shaping_build: None, mocker: MockerFixture):
    """A second line in the same file and size opens no new font."""
    font_file = fixture_font_path(font_id='noto-sans-arabic-regular')
    render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text=ARABIC_WORD, color=WHITE, antialias=True
    )
    font_spy = mocker.spy(pygame.font, 'Font')

    render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text='سل', color=WHITE, antialias=True
    )

    assert font_spy.call_count == 0
    cache = current_context().value(slot=SHAPED_FONTS_SLOT)
    assert len(cache) == 1
    assert (font_file, POINT_SIZE, 'Arab', pygame.DIRECTION_RTL) in cache


def test_the_font_cache_is_keyed_on_file_and_size(shaping_build: None):
    """Another size or another file gets its own font object."""
    arabic = fixture_font_path(font_id='noto-sans-arabic-regular')
    hebrew = fixture_font_path(font_id='noto-sans-hebrew-regular')
    for font_file, size in ((arabic, 20), (arabic, 24), (hebrew, 20)):
        render_shaped_line(
            font_file=font_file, point_size=size, text='ש', color=WHITE, antialias=True
        )

    assert set(current_context().value(slot=SHAPED_FONTS_SLOT)) == {
        (arabic, 20, 'Hebr', pygame.DIRECTION_RTL),
        (arabic, 24, 'Hebr', pygame.DIRECTION_RTL),
        (hebrew, 20, 'Hebr', pygame.DIRECTION_RTL),
    }


def test_one_file_and_size_gets_a_font_per_script_and_direction(shaping_build: None):
    """A cached font is never restyled: another script or direction is another object."""
    font_file = fixture_font_path(font_id='noto-sans-arabic-regular')
    arabic = shaped_font(
        font_file=font_file, point_size=20, script='Arab', direction=pygame.DIRECTION_RTL
    )
    mixed = shaped_font(
        font_file=font_file, point_size=20, script='Arab', direction=pygame.DIRECTION_LTR
    )

    assert arabic is not mixed


def test_none_font_file_uses_the_default_font(shaping_build: None):
    """No font file means pygame's default font."""
    surface = render_shaped_line(
        font_file=None, point_size=POINT_SIZE, text='abc', color=WHITE, antialias=True
    ).surface

    assert surface.get_width() > 0
    assert (None, POINT_SIZE, None, pygame.DIRECTION_LTR) in current_context().value(
        slot=SHAPED_FONTS_SLOT
    )


def test_vera_asked_for_arabic_draws_without_error_or_logs(
    shaping_build: None, caplog: pytest.LogCaptureFixture
):
    """A face without the script draws what it has (boxes): no crash, nothing logged."""
    vera = bundled_font_path(font_name='vera')
    caplog.clear()

    surfaces = [
        render_shaped_line(
            font_file=vera, point_size=POINT_SIZE, text=ARABIC_WORD, color=WHITE, antialias=True
        )
        for _ in range(3)
    ]

    assert all(shaped.surface.get_width() > 0 for shaped in surfaces)
    assert caplog.records == []


def test_mixed_line_keeps_its_latin_in_reading_order(shaping_build: None):
    """In 'Hi سلام' the left part is the plain left-to-right 'Hi' (Vera has no Arabic)."""
    vera = bundled_font_path(font_name='vera')
    mixed = render_shaped_line(
        font_file=vera, point_size=POINT_SIZE, text='Hi سلام', color=WHITE, antialias=False
    ).surface
    plain = _plain_render_no_antialias(font_file=vera, text='Hi')

    columns = plain.get_width()
    mixed_left = mixed.subsurface((0, 0, columns, mixed.get_height()))
    plain_padded = pygame.Surface((columns, mixed.get_height()), pygame.SRCALPHA)
    plain_padded.blit(plain, (0, 0))
    assert pygame.image.tobytes(mixed_left, 'RGBA') == pygame.image.tobytes(plain_padded, 'RGBA')


def test_color_and_antialias_are_honored(shaping_build: None):
    """The color reaches the render: every inked pixel has it."""
    font_file = fixture_font_path(font_id='noto-sans-hebrew-regular')
    surface = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text='שלום', color=(255, 0, 0), antialias=True
    ).surface

    colors = {
        tuple(surface.get_at((x, y)))[:3]
        for x in range(surface.get_width())
        for y in range(surface.get_height())
        if surface.get_at((x, y)).a > 0
    }
    assert colors == {(255, 0, 0)}


def test_antialias_off_draws_no_blended_edge_pixels(shaping_build: None):
    """Antialias off gives only fully inked or empty pixels; antialias on blends the edges."""
    font_file = fixture_font_path(font_id='noto-sans-hebrew-regular')
    smooth = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text='שלום', color=WHITE, antialias=True
    ).surface
    hard = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text='שלום', color=WHITE, antialias=False
    ).surface

    assert _alpha_values(surface=hard) <= {0, 255}
    assert len(_alpha_values(surface=smooth)) > 2


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('سلام', ['Arab']),
        ('שלום', ['Hebr']),
        ('Hi سلام', [None, 'Arab']),
        ('Hello', [None]),
        ('', [None]),
        ('Hi สวัสดี', ['Thai']),
    ],
)
def test_each_run_is_shaped_in_its_first_shaped_or_right_to_left_script(
    text: str, expected: list[str | None]
):
    """Arabic and Hebrew runs name their script, Latin gives None, Thai in Latin is Thai."""
    assert [run.script for run in line_runs(text=text)] == expected


ARABIC_FONT_ID = 'noto-sans-arabic-regular'


def _direct_render(
    *, font_file: Path, text: str, script: str | None, direction: int
) -> pygame.Surface:
    """Render text straight through pygame.font, not through the shaping module: the reference."""
    font = pygame.font.Font(font_file, POINT_SIZE)
    if script is not None:
        font.set_script(script)
    font.set_direction(direction)
    return font.render(text, antialias=False, color=WHITE)


def _pixels(*, surface: pygame.Surface, left: int, width: int, height: int) -> bytes:
    """Give a column span of a surface as RGBA bytes on a transparent box of the given height."""
    box = pygame.Surface((width, height), pygame.SRCALPHA)
    box.blit(surface, (0, 0), area=pygame.Rect(left, 0, width, surface.get_height()))
    return pygame.image.tobytes(box, 'RGBA')


def test_a_shaped_line_carries_its_baseline(shaping_build: None):
    """The render comes with its baseline row: the ascent of the line's font file and size."""
    font_file = fixture_font_path(font_id=ARABIC_FONT_ID)

    shaped = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text=ARABIC_WORD, color=WHITE, antialias=True
    )

    assert shaped.ascent == pygame.font.Font(font_file, POINT_SIZE).get_ascent()
    assert shaped.surface.get_width() > 0


@pytest.mark.parametrize(
    ('text', 'right_to_left_part'),
    [('Hi سلام', ARABIC_WORD), ('Hi سلام عليكم!', 'سلام عليكم')],
)
def test_the_arabic_of_a_left_to_right_line_reads_right_to_left(
    shaping_build: None, text: str, right_to_left_part: str
):
    """The Arabic of a Latin line draws as it does alone, right to left, after the Latin.

    Two Arabic words with a space between them stay one right-to-left run, in their order. The
    reference is pygame.font's own render of each part (the Arabic face has no Latin: boxes).
    """
    font_file = fixture_font_path(font_id=ARABIC_FONT_ID)
    shaped = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text=text, color=WHITE, antialias=False
    ).surface
    latin = _direct_render(
        font_file=font_file, text='Hi ', script=None, direction=pygame.DIRECTION_LTR
    )
    arabic = _direct_render(
        font_file=font_file, text=right_to_left_part, script='Arab', direction=pygame.DIRECTION_RTL
    )
    height = shaped.get_height()

    assert _pixels(
        surface=shaped, left=latin.get_width(), width=arabic.get_width(), height=height
    ) == (_pixels(surface=arabic, left=0, width=arabic.get_width(), height=height))


def test_the_digits_of_a_right_to_left_line_keep_their_order(shaping_build: None):
    """In 'سلام ٤٥٦' the number reads ٤٥٦ at the line's left and the word draws at its right."""
    font_file = fixture_font_path(font_id=ARABIC_FONT_ID)
    shaped = render_shaped_line(
        font_file=font_file, point_size=POINT_SIZE, text='سلام ٤٥٦', color=WHITE, antialias=False
    ).surface
    digits = _direct_render(
        font_file=font_file, text='٤٥٦', script=None, direction=pygame.DIRECTION_LTR
    )
    word = _direct_render(
        font_file=font_file, text=ARABIC_WORD, script='Arab', direction=pygame.DIRECTION_RTL
    )
    height = shaped.get_height()
    word_left = shaped.get_width() - word.get_width()

    assert _pixels(surface=shaped, left=0, width=digits.get_width(), height=height) == _pixels(
        surface=digits, left=0, width=digits.get_width(), height=height
    )
    assert _pixels(surface=shaped, left=word_left, width=word.get_width(), height=height) == (
        _pixels(surface=word, left=0, width=word.get_width(), height=height)
    )


@pytest.mark.parametrize(
    ('text', 'expected_runs'),
    [
        ('abc', [('abc', None, pygame.DIRECTION_LTR)]),
        ('42 !', [('42 !', None, pygame.DIRECTION_LTR)]),
        ('क्ष', [('क्ष', 'Deva', pygame.DIRECTION_LTR)]),
        ('שלום', [('שלום', 'Hebr', pygame.DIRECTION_RTL)]),
        (
            'Hi سلام عليكم!',
            [
                ('Hi ', None, pygame.DIRECTION_LTR),
                ('سلام عليكم', 'Arab', pygame.DIRECTION_RTL),
                ('!', None, pygame.DIRECTION_LTR),
            ],
        ),
        (
            'سلام ٤٥٦',
            [('٤٥٦', 'Arab', pygame.DIRECTION_LTR), ('سلام ', 'Arab', pygame.DIRECTION_RTL)],
        ),
        (
            'שלום 1,234.5!',
            [
                ('!', 'Hebr', pygame.DIRECTION_RTL),
                ('1,234.5', 'Hebr', pygame.DIRECTION_LTR),
                ('שלום ', 'Hebr', pygame.DIRECTION_RTL),
            ],
        ),
        ('Hi ١٢٣', [('Hi ', None, pygame.DIRECTION_LTR), ('١٢٣', 'Arab', pygame.DIRECTION_LTR)]),
        ('سلام Hi', [('سلام', 'Arab', pygame.DIRECTION_RTL), (' Hi', None, pygame.DIRECTION_LTR)]),
        (
            'Hi שלום ok',
            [
                ('Hi ', None, pygame.DIRECTION_LTR),
                ('שלום', 'Hebr', pygame.DIRECTION_RTL),
                (' ok', None, pygame.DIRECTION_LTR),
            ],
        ),
    ],
)
def test_line_runs_follow_the_direction_rule(
    text: str, expected_runs: list[tuple[str, str | None, int]]
):
    """Runs, left to right as drawn, follow the direction rule.

    Right-to-left letters and the neutrals between them form a right-to-left run; a
    right-to-left run's numbers are left-to-right runs in its order.
    """
    assert [(run.text, run.script, run.direction) for run in line_runs(text=text)] == expected_runs


def test_line_runs_hold_every_character_once():
    """The runs together hold every character of the line exactly once (any order)."""
    text = 'Hi سلام ٤٥٦, שלום 12.5 ok क्ष!'

    assert sorted(''.join(run.text for run in line_runs(text=text))) == sorted(text)
