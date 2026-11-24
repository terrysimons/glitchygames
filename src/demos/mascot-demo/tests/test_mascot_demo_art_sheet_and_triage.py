"""The art code's sheet and triage commands, run as the owner runs them.

``mascot_demo_art.sheet`` renders one owl's sheet, or several owls' stacked
into one PNG, from the demo's sprite files or a file named with ``--sprite``;
``mascot_demo_art.triage`` zooms in on chosen frames (``zoom``) and checks frames for
solid pixels on the canvas sides, repeated frames and missing animations (``check``).

The art code is not in the wheel, so a non-editable install has no ``mascot_demo_art``:
as in test_mascot_demo_art.py, each command runs in a child process from the demo's
``src/`` folder on the dummy SDL drivers. The drawing happens in the child, so these tests draw
no frame of their own (no ``draws_frames`` mark: a marked test that draws nothing fails); they
read the PNGs the commands write.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pygame
import pytest

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command

# src/demos/mascot-demo/tests/ -> the demo's src/ and its sprites
DEMO_SOURCE_DIRECTORY = Path(__file__).resolve().parents[1] / 'src'
SPRITES_DIRECTORY = DEMO_SOURCE_DIRECTORY / 'mascot_demo' / 'sprites'
SHEET_MODULE = 'mascot_demo_art.sheet'
TRIAGE_MODULE = 'mascot_demo_art.triage'
# A command loads and draws a 250 KB sprite in about a second; allow for a cold, loaded machine
COMMAND_TIMEOUT_SECONDS = 120.0
# The sheet's bottom margin, below its last block (sheet.MARGIN)
SHEET_BOTTOM_MARGIN = 18
# The demo's background, zoom's default (mascot_demo.game.BACKGROUND_COLOR)
DEMO_BACKGROUND = (38, 54, 80)
# zoom's default scale and the space around each frame (triage.DEFAULT_ZOOM_SCALE, PADDING)
ZOOM_SCALE = 8
ZOOM_PADDING = 4
FRAME_SIZE = 32
ZOOM_CELL = FRAME_SIZE * ZOOM_SCALE + 2 * ZOOM_PADDING
# The demo's animations: idle, walk and fly in eight directions, and ten emotes
ANIMATION_COUNT = 34


def run_python(*arguments: str) -> tuple[int, str]:
    """Run Python in a child process on the dummy SDL drivers, from the demo's ``src/``.

    Returns:
        The child's exit code and its output (standard output and error together).

    """
    environment = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'}
    # python -m and -c must put the working directory (the demo's src/) on the child's path
    environment.pop('PYTHONSAFEPATH', None)
    completed = run_command(
        command=[sys.executable, *arguments],
        environment=environment,
        timeout_seconds=COMMAND_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=DEMO_SOURCE_DIRECTORY,
    )
    return completed.returncode, completed.stdout


def run_tool(module: str, *arguments: str) -> tuple[int, str]:
    """Run an art tool's module (``python -m``) in a child process.

    Returns:
        The child's exit code and its output.

    """
    return run_python('-m', module, *arguments)


def read_png(path: Path) -> tuple[tuple[int, int], bytes]:
    """Return a PNG's size and its pixels as RGBA bytes.

    Returns:
        (width, height) and the pixels.

    """
    image = pygame.image.load(str(path))
    return image.get_size(), pygame.image.tobytes(image, 'RGBA')


def top_rows(pixels: bytes, *, width: int, height: int) -> bytes:
    """Return the first ``height`` rows of RGBA pixels ``width`` wide.

    Returns:
        Those rows' bytes.

    """
    return pixels[: width * height * 4]


def render_sheet(tmp_path: Path, name: str, *arguments: str) -> tuple[tuple[int, int], bytes]:
    """Render a sheet into ``tmp_path / name`` and read it back.

    Returns:
        The sheet's size and pixels.

    """
    output = tmp_path / name
    exit_code, printed = run_tool(SHEET_MODULE, *arguments, '--output', str(output))
    assert exit_code == ExitCode.SUCCESS, printed
    return read_png(output)


def test_one_owls_sheet_comes_from_its_shipped_file_or_the_file_named(tmp_path):
    """``hertz`` reads the shipped file; ``--sprite`` reads the file it names, edits and all."""
    shipped_size, shipped = render_sheet(tmp_path, 'shipped.png', 'hertz')
    # The same file under another folder, as a fresh build would be: the same sheet
    copy_path = tmp_path / 'hertz.toml'
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    copy_path.write_text(text, encoding='utf-8')
    copy_size, copy = render_sheet(tmp_path, 'copy.png', '--sprite', str(copy_path))
    # One pixel of the first frame changed, as an edit would: a different sheet
    first_row = text.index('pixels = """\n') + len('pixels = """\n')
    replacement = 'o' if text[first_row] != 'o' else '@'
    copy_path.write_text(text[:first_row] + replacement + text[first_row + 1 :], encoding='utf-8')
    _edited_size, edited = render_sheet(tmp_path, 'edited.png', '--sprite', str(copy_path))

    assert copy_size == shipped_size
    # Compared as booleans: a failure names the test, not two multi-megabyte byte strings
    copy_matches = copy == shipped
    edit_shows = edited != shipped
    assert copy_matches, 'the copy read through --sprite drew another sheet'
    assert edit_shows, 'the edited copy drew the shipped sheet: --sprite was not read'


def test_several_owls_stack_their_own_sheets_in_the_order_named(tmp_path):
    """Two owls make one PNG: each one's block is its own sheet, the first named on top."""
    (hertz_width, hertz_height), hertz = render_sheet(tmp_path, 'hertz.png', 'hertz')
    (nixie_width, nixie_height), nixie = render_sheet(tmp_path, 'nixie.png', 'nixie')
    (width, height), both = render_sheet(tmp_path, 'both.png', 'hertz', 'nixie')
    (_, _), reversed_order = render_sheet(tmp_path, 'reversed.png', 'nixie', 'hertz')

    assert width == max(hertz_width, nixie_width)
    # One bottom margin for the whole sheet, not one per owl
    assert height == hertz_height + nixie_height - SHEET_BOTTOM_MARGIN
    # Both owls' widest animation has eight frames, so each block is its sheet, pixel for pixel
    assert hertz_width == nixie_width
    hertz_block = hertz_height - SHEET_BOTTOM_MARGIN
    hertz_on_top = top_rows(both, width=width, height=hertz_block) == top_rows(
        hertz, width=width, height=hertz_block
    )
    assert hertz_on_top, "the two-owl sheet's top block is not hertz's sheet"
    nixie_block = nixie_height - SHEET_BOTTOM_MARGIN
    nixie_on_top = top_rows(reversed_order, width=width, height=nixie_block) == top_rows(
        nixie, width=width, height=nixie_block
    )
    assert nixie_on_top, "named first, nixie's sheet is not the top block"


def test_an_animation_name_picks_that_animation_and_a_prefix_picks_its_family(tmp_path):
    """``--animation idle_s`` shows idle_s alone (not idle_se); ``emote_`` shows every emote."""
    output = tmp_path / 'chosen.png'

    exit_code, printed = run_tool(
        SHEET_MODULE,
        'hertz',
        '--animation',
        'idle_s',
        '--animation',
        'emote_',
        '--output',
        str(output),
    )

    assert exit_code == ExitCode.SUCCESS, printed
    listed = [line.split(':')[0].strip() for line in printed.splitlines() if line.startswith('  ')]
    assert listed[0] == 'idle_s'
    assert 'idle_se' not in listed
    assert len(listed) == 1 + 10
    assert all(name.startswith('emote_') for name in listed[1:])


def test_a_sheet_needs_an_owl_and_each_owl_its_file(tmp_path):
    """No owl and no --sprite is a usage error; an owl with no sprite file is missing input."""
    output = tmp_path / 'sheet.png'

    nothing_code, nothing_printed = run_tool(SHEET_MODULE, '--output', str(output))
    missing_code, missing_printed = run_tool(SHEET_MODULE, 'no-such-owl', '--output', str(output))

    assert nothing_code == ExitCode.ARGUMENT_PARSER_ERROR, nothing_printed
    assert missing_code == ExitCode.MISSING_INPUT, missing_printed
    assert 'no-such-owl.toml' in missing_printed
    assert not output.exists()


def test_zoom_draws_one_row_per_selection_over_the_demos_background(tmp_path):
    """``idle_s:0,2 fly_e`` is two rows: two frames, then all six; ``--flat`` makes one row."""
    rows_path = tmp_path / 'rows.png'
    flat_path = tmp_path / 'flat.png'

    exit_code, printed = run_tool(
        TRIAGE_MODULE, 'zoom', 'hertz', 'idle_s:0,2', 'fly_e', '--output', str(rows_path)
    )
    flat_code, flat_printed = run_tool(
        TRIAGE_MODULE, 'zoom', 'hertz', 'idle_s:0,2', 'fly_e', '--flat', '--output', str(flat_path)
    )

    assert exit_code == ExitCode.SUCCESS, printed
    assert flat_code == ExitCode.SUCCESS, flat_printed
    assert 'idle_s: 2 frames' in printed
    assert 'fly_e: 6 frames' in printed
    rows_image = pygame.image.load(str(rows_path))
    assert rows_image.get_size() == (6 * ZOOM_CELL, 2 * ZOOM_CELL)
    # The padding around a frame, and the empty cells after idle_s's two, are the background
    assert tuple(rows_image.get_at((0, 0)))[:3] == DEMO_BACKGROUND
    assert tuple(rows_image.get_at((3 * ZOOM_CELL, ZOOM_CELL // 2)))[:3] == DEMO_BACKGROUND
    flat_image = pygame.image.load(str(flat_path))
    assert flat_image.get_size() == (8 * ZOOM_CELL, ZOOM_CELL)


def test_zoom_refuses_a_selection_naming_nothing(tmp_path):
    """An animation the owl lacks, or a frame past its end, is refused by name; nothing written."""
    output = tmp_path / 'zoom.png'

    unknown_code, unknown_printed = run_tool(
        TRIAGE_MODULE, 'zoom', 'hertz', 'swim_s', '--output', str(output)
    )
    past_code, past_printed = run_tool(
        TRIAGE_MODULE, 'zoom', 'hertz', 'idle_s:99', '--output', str(output)
    )

    assert unknown_code == ExitCode.UNUSABLE_INPUT, unknown_printed
    assert "'swim_s'" in unknown_printed
    assert past_code == ExitCode.UNUSABLE_INPUT, past_printed
    assert "idle_s: no frame '99'" in past_printed
    assert not output.exists()


def plant_defects(*, text: str) -> str:
    """Return a sprite file with walk_s's frame 1 a copy of frame 0, with a solid left column.

    Frame 1 repeats frame 0 except its first row's first pixel, the outline glyph ``o`` (opaque),
    so frame 1 touches the left side; and the last animation (emote_idea) is cut off.

    Returns:
        The planted file's text.

    """
    start = text.index('namespace = "walk_s"\nframe_interval')
    frame_zero = text.index('pixels = """\n', start) + len('pixels = """\n')
    frame_zero_end = text.index('"""', frame_zero)
    frame_one = text.index('pixels = """\n', frame_zero_end) + len('pixels = """\n')
    frame_one_end = text.index('"""', frame_one)
    copied = 'o' + text[frame_zero + 1 : frame_zero_end]
    planted = text[:frame_one] + copied + text[frame_one_end:]
    last_animation = planted.rindex('[[animation]]')
    colors = planted.index('[colors', last_animation)
    return planted[:last_animation] + planted[colors:]


def test_check_finds_planted_side_contact_repeats_and_a_missing_animation(tmp_path):
    """The shipped owl passes; the same owl with defects planted is reported, each by frame."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    planted_path = tmp_path / 'hertz.toml'
    planted_path.write_text(plant_defects(text=text), encoding='utf-8')

    clean_code, clean_printed = run_tool(TRIAGE_MODULE, 'check', 'hertz', '--animation', 'walk_s')
    planted_code, planted_printed = run_tool(
        TRIAGE_MODULE, 'check', 'hertz', '--sprite', str(planted_path), '--animation', 'walk_s'
    )

    assert clean_code == ExitCode.SUCCESS, clean_printed
    assert 'hertz: 0 problems' in clean_printed
    assert planted_code == ExitCode.UNUSABLE_INPUT, planted_printed
    assert 'hertz: walk_s frame 1: solid pixels on left' in planted_printed
    assert 'hertz: missing animation emote_idea' in planted_printed
    assert 'hertz: 2 problems' in planted_printed


def test_check_reports_a_repeated_frame_and_takes_soft_glyphs(tmp_path):
    """A frame equal to the one before is reported; ``--soft`` lets a glyph touch the sides."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    start = text.index('namespace = "walk_s"\nframe_interval')
    frame_zero = text.index('pixels = """\n', start) + len('pixels = """\n')
    frame_zero_end = text.index('"""', frame_zero)
    frame_one = text.index('pixels = """\n', frame_zero_end) + len('pixels = """\n')
    frame_one_end = text.index('"""', frame_one)
    repeated = text[:frame_one] + text[frame_zero:frame_zero_end] + text[frame_one_end:]
    planted_path = tmp_path / 'repeated.toml'
    planted_path.write_text(repeated, encoding='utf-8')
    arguments = ('check', 'hertz', '--sprite', str(planted_path), '--animation', 'walk_s')

    repeated_code, repeated_printed = run_tool(TRIAGE_MODULE, *arguments)
    top_code, top_printed = run_tool(TRIAGE_MODULE, *arguments, '--sides', 'top')
    soft_code, soft_printed = run_tool(TRIAGE_MODULE, *arguments, '--sides', 'top', '--soft', 'oIH')

    assert repeated_code == ExitCode.UNUSABLE_INPUT, repeated_printed
    assert 'hertz: walk_s frame 1: repeats frame 0' in repeated_printed
    # Hertz's antenna reaches the top row in every walk frame: solid unless its glyphs are soft
    assert 'walk_s frame 0: solid pixels on top' in top_printed, top_code
    assert 'solid pixels' not in soft_printed, soft_code


def test_check_reports_a_glyph_outside_the_brief_and_a_color_close_to_the_key(tmp_path):
    """A color ``!`` (not one of the brief's 64 characters) near magenta is reported twice."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    planted_path = tmp_path / 'planted.toml'
    planted_path.write_text(
        text + '\n[colors."!"]\nred = 250\ngreen = 10\nblue = 240\n', encoding='utf-8'
    )

    exit_code, printed = run_tool(
        TRIAGE_MODULE, 'check', 'hertz', '--sprite', str(planted_path), '--animation', 'walk_s'
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert "glyph '!' is not one of the brief's 64 characters" in printed
    assert "glyph '!' (250, 10, 240) is close to the magenta key" in printed
    assert 'hertz: 2 problems' in printed


def test_clip_reports_edges_and_dropped_paints_by_the_function_that_drew_them():
    """Hertz's shadow and outline spill past the frame: reported per drawing function and side."""
    exit_code, printed = run_tool(TRIAGE_MODULE, 'clip', 'hertz')

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'hertz: edge top:' in printed
    assert 'hertz: dropped ' in printed
    assert ' paints in locomotion:animations: past ' in printed
    assert 'owl:draw_shadow' in printed
    dropped_line = next(line for line in printed.splitlines() if 'paints dropped' in line)
    assert int(dropped_line.split()[1]) > 0


def test_a_margin_draws_what_the_frame_drops_and_measures_it():
    """With a 4-pixel margin nothing is dropped, and the frames hold more than the frame."""
    exit_code, printed = run_tool(TRIAGE_MODULE, 'clip', 'hertz', '--margin', '4')

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'hertz: 0 paints dropped off the canvas' in printed
    extent_line = next(line for line in printed.splitlines() if 'the frames hold' in line)
    # The line reads: with a 4-pixel margin, the frames hold x LEFT..RIGHT, y TOP..BOTTOM
    x_range, y_range = extent_line.split('hold x ')[1].split(' (')[0].split(', y ')
    left, right = (int(value) for value in x_range.split('..'))
    top, bottom = (int(value) for value in y_range.split('..'))
    assert left >= -4
    assert right <= FRAME_SIZE + 3
    assert top >= -4
    assert bottom <= FRAME_SIZE + 3
    assert left < 0 or top < 0 or right >= FRAME_SIZE or bottom >= FRAME_SIZE


# Measures a one-module owl whose drawing makes no canvas_bounds.GlyphGrid
UNHOOKED_OWL = """
from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter
from mascot_demo_art.clipping import ClipError, measure_owl

def animations():
    frame = ['@' * 32 for _ in range(32)]
    return [('idle_s', 0.1, [frame])]

owl = OwlCharacter(
    stem='unhooked',
    palette={'@': (255, 0, 255, 255)},
    transparency_key='@',
    modules=(DrawingModule(name='idle', animations=animations),),
)
try:
    measure_owl(character=owl)
except ClipError as error:
    print('refused:', error)
"""


def test_an_owl_whose_canvas_has_no_bounds_hook_is_refused_not_reported_clean():
    """An unhooked owl would drop paints silently: measuring it is refused by name."""
    exit_code, printed = run_python('-c', UNHOOKED_OWL)

    assert exit_code == ExitCode.SUCCESS, printed
    assert 'refused: unhooked: its canvas keeps no canvas_bounds.GlyphGrid' in printed


# Measures a one-module owl whose frame is one ellipse filled by Grimwire's own fill_ellipse,
# centered on the frame's left edge (x 0, radius 3, so it reaches x -3), at the margin in argv[1]
FILL_PAST_THE_EDGE_OWL = """
import sys

from mascot_demo_art.clipping import measure_owl
from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter
from mascot_demo_art.owls.grimwire.owl import Ellipse, fill_ellipse, new_canvas

def animations():
    canvas = new_canvas('s')
    fill_ellipse(canvas, Ellipse(center_x=0, center_y=16, radius_x=3, radius_y=3), 'a')
    return [('idle_s', 0.1, [canvas.layers['body'].rows(empty='@')])]

owl = OwlCharacter(
    stem='fill',
    palette={'@': (255, 0, 255, 255), 'a': (0, 0, 0, 255)},
    transparency_key='@',
    modules=(DrawingModule(name='idle', animations=animations),),
)
measurement = measure_owl(character=owl, margin=int(sys.argv[1]))
extent = measurement.extent
print('extent', extent.left, extent.right, 'dropped', len(measurement.dropped))
"""


@pytest.mark.parametrize(
    ('margin', 'expected'),
    [
        # The frame: the ellipse's right half, and its left half is simply not on the canvas
        (0, 'extent 0 3 dropped 0'),
        # A margin draws the part past the edge, so the measurement sees the fill overflow
        (4, 'extent -3 3 dropped 0'),
    ],
)
def test_a_fill_past_the_frame_edge_is_drawn_into_the_margin_and_measured(margin, expected):
    """A shape filled over the canvas's own bounds overflows into the margin, where clip sees it.

    A fill looping over the frame's size (``range(SIZE)``) would stop at the frame and report
    the overflowing shape as fitting.
    """
    exit_code, printed = run_python('-c', FILL_PAST_THE_EDGE_OWL, str(margin))

    assert exit_code == ExitCode.SUCCESS, printed
    assert expected in printed


# Measures a one-module owl drawn in 2x2 cells, as Byte is, at the margin given in argv[1]: it
# paints the first and the last whole cell the grown canvas holds, so its frames reach exactly
# those cells' outer pixels, and prints the extent the measurement gives
CELL_OWL_EXTENT = """
import sys

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.clipping import measure_owl
from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter

CELL_PIXELS = 2

def animations():
    grid = GlyphGrid(fill='@', cell_pixels=CELL_PIXELS)
    grid.set(x=grid.low, y=grid.low, glyph='a')
    grid.set(x=grid.high - 1, y=grid.high - 1, glyph='a')
    frame = [
        ''.join(glyph * CELL_PIXELS for glyph in row)
        for row in grid.rows()
        for _ in range(CELL_PIXELS)
    ]
    return [('idle_s', 0.1, [frame])]

owl = OwlCharacter(
    stem='cells',
    palette={'@': (255, 0, 255, 255), 'a': (0, 0, 0, 255)},
    transparency_key='@',
    modules=(DrawingModule(name='idle', animations=animations),),
)
extent = measure_owl(character=owl, margin=int(sys.argv[1])).extent
print('extent', extent.left, extent.right, extent.top, extent.bottom)
"""


@pytest.mark.parametrize(
    ('margin', 'expected'),
    [
        # An even margin: the cells fill the grown canvas, -2 to 33
        (2, 'extent -2 33 -2 33'),
        # An odd margin: the canvas is -3 to 34, but its whole 2x2 cells are -2 to 33
        (3, 'extent -2 33 -2 33'),
        (5, 'extent -4 35 -4 35'),
    ],
)
def test_a_cell_owls_extent_is_placed_by_its_first_whole_cell(margin, expected):
    """Byte's 2x2 cells: an odd margin's frames start at the first whole cell, not at -margin."""
    exit_code, printed = run_python('-c', CELL_OWL_EXTENT, str(margin))

    assert exit_code == ExitCode.SUCCESS, printed
    assert expected in printed


# An owl that makes a pixel grid and a 2x2-cell grid: at margin 3 they start at -3 and -2
MIXED_GRIDS_OWL = """
from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.clipping import ClipError, measure_owl
from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter

def animations():
    GlyphGrid(fill='@', cell_pixels=2)
    return [('idle_s', 0.1, [GlyphGrid(fill='@').rows()])]

owl = OwlCharacter(
    stem='mixed',
    palette={'@': (255, 0, 255, 255)},
    transparency_key='@',
    modules=(DrawingModule(name='idle', animations=animations),),
)
try:
    measure_owl(character=owl, margin=3)
except ClipError as error:
    print('refused:', error)
"""


def test_grids_that_start_at_different_pixels_are_refused_not_guessed():
    """Two canvases with different first pixels leave the frames' placement ambiguous."""
    exit_code, printed = run_python('-c', MIXED_GRIDS_OWL)

    assert exit_code == ExitCode.SUCCESS, printed
    assert 'refused: mixed: its canvases start at different pixels [-3, -2]' in printed


# Builds an owl's frames normally and inside a margin-0 measurement: the hook changes nothing,
# and the owl's canvases were made through canvas_bounds (so clip measures it, not refuses it)
MEASURING_CHANGES_NOTHING = """
import sys

from mascot_demo_art.build import load_character
from mascot_demo_art.canvas_bounds import measure_canvas
from mascot_demo_art.owl_sprite import collect_animations

owl = load_character(stem=sys.argv[1])
plain = collect_animations(character=owl)
with measure_canvas(drawing_modules=frozenset(), margin=0) as measurement:
    measured = collect_animations(character=owl)
print('same' if plain == measured else 'different', measurement.canvases_made > 0)
"""
# Every owl package in owls/ (the art code is not importable here: see the docstring)
EVERY_OWL = sorted(
    path.parent.name
    for path in (DEMO_SOURCE_DIRECTORY / 'mascot_demo_art' / 'owls').glob('*/__init__.py')
)


def test_every_owl_package_is_found():
    """The owl scan sees the 33 owls, so the measurement test below covers each one."""
    assert len(EVERY_OWL) == len(list(SPRITES_DIRECTORY.glob('*.toml')))


@pytest.mark.parametrize('owl', EVERY_OWL)
def test_measuring_at_no_margin_draws_the_frames_a_build_draws(owl):
    """Each owl is hooked, and the recorder only records: measured frames equal a build's."""
    exit_code, printed = run_python('-c', MEASURING_CHANGES_NOTHING, owl)

    assert exit_code == ExitCode.SUCCESS, printed
    assert 'same True' in printed


# Tempest's brief: idles of four to six frames, walks and flights of six, emotes of six to eight
TEMPEST_FRAME_COUNTS = ('idle=4-6', 'walk=6', 'fly=6', 'emote_=6-8')


def test_frame_counts_inside_their_ranges_report_nothing_and_outside_name_each_animation():
    """Tempest holds its brief's counts; ``idle=5`` names exactly its idles of another count."""
    count_arguments = [part for rule in TEMPEST_FRAME_COUNTS for part in ('--frame-count', rule)]

    _code, brief_printed = run_tool(TRIAGE_MODULE, 'check', 'tempest', *count_arguments)
    _narrow_code, narrow_printed = run_tool(
        TRIAGE_MODULE, 'check', 'tempest', '--frame-count', 'idle=5'
    )

    assert 'frames (expected' not in brief_printed
    narrow_lines = [line for line in narrow_printed.splitlines() if 'frames (expected 5)' in line]
    assert narrow_lines, narrow_printed
    assert all(line.startswith('tempest: idle_') for line in narrow_lines)
    sprite_text = (SPRITES_DIRECTORY / 'tempest.toml').read_text(encoding='utf-8')
    idle_counts = {
        block.split('"', 2)[1]: block.count('[[animation.frame]]')
        for block in sprite_text.split('[[animation]]\nnamespace = ')[1:]
        if block.startswith('"idle_')
    }
    expected = sorted(name for name, count in idle_counts.items() if count != 5)
    named = sorted(line.split(': ')[1] for line in narrow_lines)
    assert named == expected


def test_a_frame_count_that_is_not_a_name_and_a_range_is_refused():
    """``--frame-count idle`` (no range) and ``idle=four`` stop at the command line."""
    no_range_code, no_range_printed = run_tool(
        TRIAGE_MODULE, 'check', 'tempest', '--frame-count', 'idle'
    )
    words_code, words_printed = run_tool(
        TRIAGE_MODULE, 'check', 'tempest', '--frame-count', 'idle=four'
    )

    assert no_range_code == ExitCode.ARGUMENT_PARSER_ERROR, no_range_printed
    assert words_code == ExitCode.ARGUMENT_PARSER_ERROR, words_printed
    assert 'NAME=LEAST or NAME=LEAST-MOST' in no_range_printed


def test_pose_draws_one_cell_per_direction_and_a_set_field_changes_the_pose(tmp_path):
    """``pose farad s e`` is one row of two cells; ``--set beak_open=2`` changes the drawing."""
    default_path = tmp_path / 'default.png'
    changed_path = tmp_path / 'changed.png'
    every_path = tmp_path / 'every.png'

    default_code, default_printed = run_tool(
        TRIAGE_MODULE, 'pose', 'farad', 's', 'e', '--output', str(default_path)
    )
    changed_code, changed_printed = run_tool(
        TRIAGE_MODULE,
        'pose',
        'farad',
        's',
        'e',
        '--set',
        'beak_open=2',
        '--set',
        'wings="spread"',
        '--output',
        str(changed_path),
    )
    every_code, every_printed = run_tool(
        TRIAGE_MODULE, 'pose', 'farad', '--output', str(every_path)
    )

    assert default_code == ExitCode.SUCCESS, default_printed
    assert changed_code == ExitCode.SUCCESS, changed_printed
    assert every_code == ExitCode.SUCCESS, every_printed
    default_size, default_pixels = read_png(default_path)
    changed_size, changed_pixels = read_png(changed_path)
    assert default_size == changed_size == (2 * ZOOM_CELL, ZOOM_CELL)
    assert default_pixels != changed_pixels
    assert read_png(every_path)[0] == (8 * ZOOM_CELL, ZOOM_CELL)


def test_pose_draws_the_frame_the_owls_own_drawing_gives(tmp_path):
    """A pose's cell holds exactly the rows the owl's pose_preview draws for that direction."""
    output = tmp_path / 'pose.png'
    exit_code, printed = run_tool(
        TRIAGE_MODULE, 'pose', 'tempest', 'n', '--set', 'shadow=0', '--output', str(output)
    )
    rows_code, rows_printed = run_python(
        '-c',
        'from mascot_demo_art.build import load_character\n'
        "preview = load_character(stem='tempest').pose_preview\n"
        "pose = preview.pose_class.model_validate({'shadow': 0})\n"
        "print('ROWS', ''.join(preview.draw('n', pose)))\n",
    )

    assert exit_code == ExitCode.SUCCESS, printed
    assert rows_code == ExitCode.SUCCESS, rows_printed
    glyphs = rows_printed.split('ROWS ', 1)[1].strip()
    image = pygame.image.load(str(output))
    # Each sprite pixel is a ZOOM_SCALE square inside the padding; the key is the background
    for index, glyph in enumerate(glyphs):
        x, y = index % FRAME_SIZE, index // FRAME_SIZE
        center = (ZOOM_PADDING + x * ZOOM_SCALE + 1, ZOOM_PADDING + y * ZOOM_SCALE + 1)
        is_background = tuple(image.get_at(center))[:3] == DEMO_BACKGROUND
        assert is_background == (glyph == '@'), (x, y, glyph)


def test_pose_is_refused_for_an_owl_without_a_preview_a_bad_field_and_a_bad_direction(tmp_path):
    """Hertz offers no pose preview; an unknown field and an unknown direction are named."""
    output = tmp_path / 'pose.png'

    hertz_code, hertz_printed = run_tool(TRIAGE_MODULE, 'pose', 'hertz', '--output', str(output))
    field_code, field_printed = run_tool(
        TRIAGE_MODULE, 'pose', 'farad', '--set', 'antlers=3', '--output', str(output)
    )
    direction_code, direction_printed = run_tool(
        TRIAGE_MODULE, 'pose', 'farad', 'up', '--output', str(output)
    )

    assert hertz_code == ExitCode.UNUSABLE_INPUT, hertz_printed
    assert 'hertz: its CHARACTER has no pose_preview' in hertz_printed
    assert field_code == ExitCode.UNUSABLE_INPUT, field_printed
    assert 'antlers' in field_printed
    assert direction_code == ExitCode.OPTIONS_REFUSED, direction_printed
    assert 'no direction up' in direction_printed
    assert not output.exists()


def test_pose_and_clip_name_an_owl_that_does_not_exist(tmp_path):
    """An owl stem with no package in owls/ is reported as no owl of that name."""
    pose_code, pose_printed = run_tool(
        TRIAGE_MODULE, 'pose', 'nosuchowl', '--output', str(tmp_path / 'pose.png')
    )
    clip_code, clip_printed = run_tool(
        TRIAGE_MODULE, 'clip', 'nosuchowl', '--sprite', str(SPRITES_DIRECTORY / 'hertz.toml')
    )

    assert pose_code == ExitCode.MISSING_INPUT, pose_printed
    assert 'no owl named nosuchowl' in pose_printed
    assert clip_code == ExitCode.MISSING_INPUT, clip_printed
    assert 'no owl named nosuchowl' in clip_printed


# Adds an owl package whose character module imports a module that is not installed (a folder
# appended to the owls package's path, so nothing is written into the repository), then runs
# triage pose or clip on it: argv[1] the folder, argv[2] the subcommand
OWL_WITH_A_MISSING_DEPENDENCY = """
import sys
from pathlib import Path

import mascot_demo_art.owls
from mascot_demo_art import triage

folder = Path(sys.argv[1])
(folder / 'broken').mkdir()
(folder / 'broken' / '__init__.py').write_text('', encoding='utf-8')
(folder / 'broken' / 'character.py').write_text('import no_such_dependency\\n', encoding='utf-8')
mascot_demo_art.owls.__path__.append(str(folder))
sprite = str(Path('mascot_demo', 'sprites', 'hertz.toml'))
arguments = {
    'pose': ['pose', 'broken', '--output', str(folder / 'pose.png')],
    'clip': ['clip', 'broken', '--sprite', sprite],
}[sys.argv[2]]
try:
    triage.main(arguments)
except ModuleNotFoundError as error:
    print('raised for', error.name)
"""


@pytest.mark.parametrize('subcommand', ['pose', 'clip'])
def test_a_missing_dependency_of_an_owl_is_not_reported_as_a_missing_owl(subcommand, tmp_path):
    """A module the owl's own code imports that is missing propagates; it is not "no owl"."""
    exit_code, printed = run_python('-c', OWL_WITH_A_MISSING_DEPENDENCY, str(tmp_path), subcommand)

    assert exit_code == ExitCode.SUCCESS, printed
    assert 'raised for no_such_dependency' in printed
    assert 'no owl named' not in printed


# Adds an owl package (a folder appended to the owls package's path, so nothing is written into
# the repository: argv[1]) whose canvas subclasses the shared Canvas under another name, then
# measures it: the subclass's method paints off the canvas, called by the owl's draw_smudge (both
# in its owl.py, as every owl's canvas is; its idle module draws the frame)
CANVAS_SUBCLASS_OWL = """
import sys
from pathlib import Path

import mascot_demo_art.owls
from mascot_demo_art.clipping import measure_owl
from mascot_demo_art.owl_sprite import DrawingModule, OwlCharacter

folder = Path(sys.argv[1])
(folder / 'easel').mkdir()
(folder / 'easel' / '__init__.py').write_text('', encoding='utf-8')
(folder / 'easel' / 'owl.py').write_text('''
from mascot_demo_art.drawing.canvas import Canvas, CanvasSettings

SETTINGS = CanvasSettings(transparency_key='@')


class Easel(Canvas):
    def smudge(self):
        self.paint(x=-1, y=3, glyph='a')


def draw_smudge(canvas):
    canvas.smudge()
''', encoding='utf-8')
(folder / 'easel' / 'idle.py').write_text('''
from mascot_demo_art.owls.easel.owl import SETTINGS, Easel, draw_smudge


def animations():
    canvas = Easel(settings=SETTINGS)
    draw_smudge(canvas)
    return [('idle_s', 0.1, [canvas.rows()])]
''', encoding='utf-8')
mascot_demo_art.owls.__path__.append(str(folder))
from mascot_demo_art.owls.easel import idle

owl = OwlCharacter(
    stem='easel',
    palette={'@': (255, 0, 255, 255), 'a': (0, 0, 0, 255)},
    transparency_key='@',
    modules=(DrawingModule(name='idle', animations=idle.animations),),
)
for paint in measure_owl(character=owl).dropped:
    print('dropped', paint.x, paint.y, 'painter', paint.painter, 'drawn by', paint.drawn_by)
"""


def test_a_canvas_subclass_of_any_name_is_the_brush_not_the_painter(tmp_path):
    """A shared Canvas subclass's method is skipped: the owl's function that called it painted.

    The class is named ``Easel``, so the fallback check by the name ``Canvas`` (for owls with a
    whole canvas of their own) would not see it.
    """
    exit_code, printed = run_python('-c', CANVAS_SUBCLASS_OWL, str(tmp_path))

    assert exit_code == ExitCode.SUCCESS, printed
    assert 'dropped -1 3 painter owl:draw_smudge drawn by idle:animations' in printed


# Exercises canvas_bounds.GlyphGrid as an owl's canvas does, and prints what it saw as JSON
GLYPH_GRID_CHILD = """
import json

from mascot_demo_art.canvas_bounds import GlyphGrid, measure_canvas

plain = GlyphGrid(fill='@')
plain.set(x=0, y=0, glyph='a')
plain.set(x=31, y=31, glyph='b')
plain.set(x=-1, y=5, glyph='c')
plain.set(x=5, y=32, glyph='c')
with measure_canvas(drawing_modules=frozenset(), margin=2) as measurement:
    grown = GlyphGrid(fill='@')
    grown.set(x=-2, y=-2, glyph='a')
    grown.set(x=-3, y=0, glyph='c')
    layers = GlyphGrid[str | None](fill=None)
    layers.set(x=0, y=0, glyph='z')
with measure_canvas(drawing_modules=frozenset(), margin=3) as odd_measurement:
    cells = GlyphGrid(fill='@', cell_pixels=2)
    cells.set(x=17, y=0, glyph='c')
mismatch = ''
try:
    plain.copy_from(other=grown)
except ValueError as error:
    mismatch = str(error)
copied = GlyphGrid(fill='@')
copied.copy_from(other=plain)
print(json.dumps({
    'plain_bounds': [plain.low, plain.high],
    'plain_rows': plain.rows(),
    'plain_outside': plain.get(x=-1, y=5),
    'first_cells': list(plain.cells())[:3],
    'grown_bounds': [grown.low, grown.high],
    'grown_corner': grown.get(x=-2, y=-2),
    'cell_bounds': [cells.low, cells.high],
    'dropped': [[paint.x, paint.y] for paint in measurement.dropped],
    'cell_dropped': [[paint.x, paint.y] for paint in odd_measurement.dropped],
    'canvases_made': measurement.canvases_made,
    'layer_rows': layers.rows(empty='@')[-2],
    'mismatch': mismatch,
    'copied_same': copied.rows() == plain.rows(),
}))
"""


def test_a_glyph_grid_bounds_every_paint_and_records_only_while_measured():
    """The frame normally, grown by the margin while measured; drops recorded only then."""
    exit_code, printed = run_python('-c', GLYPH_GRID_CHILD)

    assert exit_code == ExitCode.SUCCESS, printed
    seen = json.loads(printed.strip().splitlines()[-1])
    assert seen['plain_bounds'] == [0, FRAME_SIZE]
    assert seen['plain_rows'][0] == 'a' + '@' * (FRAME_SIZE - 1)
    assert seen['plain_rows'][-1] == '@' * (FRAME_SIZE - 1) + 'b'
    # The paints off the frame wrapped nowhere: every other row is still the key
    assert seen['plain_rows'][1:-1] == ['@' * FRAME_SIZE] * (FRAME_SIZE - 2)
    assert seen['plain_outside'] == '@'
    assert seen['first_cells'] == [[0, 0], [1, 0], [2, 0]]
    assert seen['grown_bounds'] == [-2, FRAME_SIZE + 2]
    assert seen['grown_corner'] == 'a'
    # Two-pixel cells hold the cells a 3-pixel margin's canvas (-3 to 35) holds whole: -1 to 17
    assert seen['cell_bounds'] == [-1, 17]
    # Off the grown canvas: (-3, 0); nothing before measuring was kept
    assert seen['dropped'] == [[-3, 0]]
    assert seen['canvases_made'] == 2
    # Cell 17 is past the cells' canvas, recorded at its top-left pixel
    assert seen['cell_dropped'] == [[34, 0]]
    assert seen['layer_rows'] == '@' * (FRAME_SIZE + 4)
    assert 'bounds differ' in seen['mismatch']
    assert seen['copied_same'] is True
