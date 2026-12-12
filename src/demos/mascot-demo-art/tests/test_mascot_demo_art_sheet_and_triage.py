"""The art code's sheet and triage tools, and the clipping measurement behind ``triage clip``.

``mascot_demo_art.sheet`` renders one owl's sheet, or several owls' stacked into one PNG, from the
demo's sprite files or a file named with ``--sprite``; ``mascot_demo_art.triage`` zooms in on
chosen frames (``zoom``), checks frames for solid pixels on the canvas sides, repeated frames and
missing animations (``check``), measures clipping (``clip``) and draws a pose (``pose``).

Each tool runs in this process (``run_art_tool``, conftest.py) and draws off screen: it uses the
display the test already has and never presents a frame, so these tests carry no
``draws_frames`` mark (a marked test that draws nothing fails). They read the PNGs the tools write.
The command lines themselves, run as ``python -m``, are tested in
test_mascot_demo_art_entry_points.py.
"""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.exit_codes import ExitCode
from mascot_demo_art import build, demo_files, owl_sprite, sheet, sheet_drawing, triage
from mascot_demo_art.build import load_character
from mascot_demo_art.canvas_bounds import (
    GROWN_LOOK_HIGH,
    GROWN_LOOK_LOW,
    UNATTRIBUTED,
    CanvasMeasurement,
    GlyphGrid,
    measure_canvas,
)
from mascot_demo_art.clipping import (
    ClipError,
    ClipMeasurement,
    DrawnExtent,
    DroppedArea,
    Side,
    describe_area,
    drop_report,
    dropped_areas,
    edge_report,
    measure_owl,
)
from mascot_demo_art.owl_sprite import (
    DIRECTIONS,
    FIGURE_SIZE,
    TRANSPARENCY_KEY,
    DrawingModule,
    OwlCharacter,
    OwlFrame,
    collect_animations,
)
from mascot_demo_art.owls.cinder import owl as cinder_owl
from mascot_demo_art.owls.farad import owl as farad_owl
from mascot_demo_art.owls.grimwire.owl import FRAME as GRIMWIRE_FRAME
from mascot_demo_art.owls.grimwire.owl import Ellipse, fill_ellipse, new_canvas
from mascot_demo_art.owls.kelvin import owl as kelvin_owl
from mascot_demo_art.owls.ohm import parts as ohm_parts
from mascot_demo_art.owls.puca import owl as puca_owl
from mascot_demo_art.owls.qubit import parts as qubit_parts
from mascot_demo_art.owls.strix import owl as strix_owl
from mascot_demo_art.owls.wyrd import owl as wyrd_owl

if TYPE_CHECKING:
    from glitchygames.sprites.sprite_file_schema import SpriteFile

# src/demos/mascot-demo-art/tests/ -> the repository, the demo's sprites, the art code's owls
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
SPRITES_DIRECTORY = (
    REPOSITORY_ROOT / 'src' / 'demos' / 'mascot-demo' / 'src' / 'mascot_demo' / 'sprites'
)
OWLS_DIRECTORY = Path(__file__).resolve().parents[1] / 'src' / 'mascot_demo_art' / 'owls'
# The sheet's bottom margin, below its last block (sheet.MARGIN)
SHEET_BOTTOM_MARGIN = 18
# The demo's background, zoom's default (mascot_demo.game.BACKGROUND_COLOR)
DEMO_BACKGROUND = (38, 54, 80)
# zoom's default scale and the space around each frame (triage.DEFAULT_ZOOM_SCALE, PADDING)
ZOOM_SCALE = 8
ZOOM_PADDING = 4
# The made-up owls' frame here: the figure's square, padded by nothing
SQUARE_FRAME = OwlFrame(width=FIGURE_SIZE, height=FIGURE_SIZE)
# Hertz's frame, 40x40, and Farad's, 32x42 (test_mascot_demo_art.py pins every owl's)
HERTZ_FRAME = (40, 40)
FARAD_FRAME = (32, 42)


def zoom_cell(*, frame: tuple[int, int], scale: int = ZOOM_SCALE) -> tuple[int, int]:
    """Return the size of one frame's cell in a zoom: the frame at the scale, padded around.

    Returns:
        (width, height).

    """
    width, height = frame
    return (width * scale + 2 * ZOOM_PADDING, height * scale + 2 * ZOOM_PADDING)


# The demo's animations: idle, walk and fly in eight directions, and ten emotes
ANIMATION_COUNT = 34


def read_png(path: Path) -> tuple[tuple[int, int], bytes]:
    """Return a PNG's size and its pixels as RGBA bytes.

    Returns:
        (width, height) and the pixels.

    """
    image = pygame.image.load(str(path))
    return image.get_size(), pygame.image.tobytes(image, 'RGBA')


# Rows hashed at a time: a band's bytes, not a whole sheet's, are held at once
DIGEST_BAND_ROWS = 256


def png_size(path: Path) -> tuple[int, int]:
    """Return a PNG's width and height.

    Returns:
        (width, height).

    """
    return pygame.image.load(str(path)).get_size()


def sheet_digest(path: Path, *, rows: int | None = None) -> str:
    """Return the SHA-256 of a PNG's RGBA pixels, row by row, or of its first ``rows`` rows.

    A whole sheet is tens of MiB of pixels; a test holding several of them stopped a CI machine
    at its memory limit (#346). The digest is of the same bytes ``pygame.image.tobytes(image,
    'RGBA')`` gives, so two digests are equal exactly when those bytes are, hashed a band of rows
    at a time.

    Args:
        path: The PNG.
        rows: How many rows from the top; None is every row.

    Returns:
        The digest's hex.

    """
    image = pygame.image.load(str(path))
    width, height = image.get_size()
    rows = height if rows is None else rows
    assert 0 <= rows <= height, f'{path} has {height} rows, not {rows}'
    digest = hashlib.sha256()
    for top in range(0, rows, DIGEST_BAND_ROWS):
        band = image.subsurface((0, top, width, min(DIGEST_BAND_ROWS, rows - top)))
        digest.update(pygame.image.tobytes(band, 'RGBA'))
    return digest.hexdigest()


def render_sheet(tmp_path: Path, name: str, *arguments: str, run_art_tool) -> Path:
    """Render a sheet into ``tmp_path / name``.

    Returns:
        The PNG's path (read it with ``png_size`` and ``sheet_digest``, never whole).

    """
    output = tmp_path / name
    exit_code, printed = run_art_tool(sheet.main, *arguments, '--output', str(output))
    assert exit_code == ExitCode.SUCCESS, printed
    return output


def test_one_owls_sheet_comes_from_its_shipped_file_or_the_file_named(tmp_path, run_art_tool):
    """``hertz`` reads the shipped file; ``--sprite`` reads the file it names, edits and all."""
    shipped = render_sheet(tmp_path, 'shipped.png', 'hertz', run_art_tool=run_art_tool)
    # The same file under another folder, as a fresh build would be: the same sheet
    copy_path = tmp_path / 'hertz.toml'
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    copy_path.write_text(text, encoding='utf-8')
    copy = render_sheet(tmp_path, 'copy.png', '--sprite', str(copy_path), run_art_tool=run_art_tool)
    # One pixel of the first frame changed, as an edit would: a different sheet
    first_row = text.index('pixels = """\n') + len('pixels = """\n')
    replacement = 'o' if text[first_row] != 'o' else '@'
    copy_path.write_text(text[:first_row] + replacement + text[first_row + 1 :], encoding='utf-8')
    edited = render_sheet(
        tmp_path, 'edited.png', '--sprite', str(copy_path), run_art_tool=run_art_tool
    )

    assert png_size(copy) == png_size(shipped)
    shipped_digest = sheet_digest(shipped)
    copy_matches = sheet_digest(copy) == shipped_digest
    edit_shows = sheet_digest(edited) != shipped_digest
    assert copy_matches, 'the copy read through --sprite drew another sheet'
    assert edit_shows, 'the edited copy drew the shipped sheet: --sprite was not read'


def test_several_owls_stack_their_own_sheets_in_the_order_named(tmp_path, run_art_tool):
    """Two owls make one PNG: each one's block is its own sheet, the first named on top."""
    hertz = render_sheet(tmp_path, 'hertz.png', 'hertz', run_art_tool=run_art_tool)
    nixie = render_sheet(tmp_path, 'nixie.png', 'nixie', run_art_tool=run_art_tool)
    both = render_sheet(tmp_path, 'both.png', 'hertz', 'nixie', run_art_tool=run_art_tool)
    reversed_order = render_sheet(
        tmp_path, 'reversed.png', 'nixie', 'hertz', run_art_tool=run_art_tool
    )
    hertz_width, hertz_height = png_size(hertz)
    nixie_width, nixie_height = png_size(nixie)
    width, height = png_size(both)

    assert width == max(hertz_width, nixie_width)
    # One bottom margin for the whole sheet, not one per owl
    assert height == hertz_height + nixie_height - SHEET_BOTTOM_MARGIN
    # Both owls' widest animation has eight frames, so each block is its sheet, pixel for pixel
    assert hertz_width == nixie_width
    hertz_block = hertz_height - SHEET_BOTTOM_MARGIN
    hertz_on_top = sheet_digest(both, rows=hertz_block) == sheet_digest(hertz, rows=hertz_block)
    assert hertz_on_top, "the two-owl sheet's top block is not hertz's sheet"
    nixie_block = nixie_height - SHEET_BOTTOM_MARGIN
    nixie_on_top = sheet_digest(reversed_order, rows=nixie_block) == sheet_digest(
        nixie, rows=nixie_block
    )
    assert nixie_on_top, "named first, nixie's sheet is not the top block"


def test_an_animation_name_picks_that_animation_and_a_prefix_picks_its_family(
    tmp_path, run_art_tool
):
    """``--animation idle_s`` shows idle_s alone (not idle_se); ``emote_`` shows every emote."""
    output = tmp_path / 'chosen.png'

    exit_code, printed = run_art_tool(
        sheet.main,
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


def test_a_sheet_needs_an_owl_and_each_owl_its_file(tmp_path, run_art_tool):
    """No owl and no --sprite is a usage error; an owl with no sprite file is missing input."""
    output = tmp_path / 'sheet.png'

    nothing_code, nothing_printed = run_art_tool(sheet.main, '--output', str(output))
    missing_code, missing_printed = run_art_tool(sheet.main, 'no-such-owl', '--output', str(output))

    assert nothing_code == ExitCode.ARGUMENT_PARSER_ERROR, nothing_printed
    assert missing_code == ExitCode.MISSING_INPUT, missing_printed
    assert 'no-such-owl.toml' in missing_printed
    assert not output.exists()


def test_zoom_draws_one_row_per_selection_over_the_demos_background(tmp_path, run_art_tool):
    """``idle_s:0,2 fly_e`` is two rows: two frames, then all six; ``--flat`` makes one row."""
    rows_path = tmp_path / 'rows.png'
    flat_path = tmp_path / 'flat.png'

    exit_code, printed = run_art_tool(
        triage.main, 'zoom', 'hertz', 'idle_s:0,2', 'fly_e', '--output', str(rows_path)
    )
    flat_code, flat_printed = run_art_tool(
        triage.main, 'zoom', 'hertz', 'idle_s:0,2', 'fly_e', '--flat', '--output', str(flat_path)
    )

    assert exit_code == ExitCode.SUCCESS, printed
    assert flat_code == ExitCode.SUCCESS, flat_printed
    assert 'idle_s: 2 frames' in printed
    assert 'fly_e: 6 frames' in printed
    cell_width, cell_height = zoom_cell(frame=HERTZ_FRAME)
    rows_image = pygame.image.load(str(rows_path))
    assert rows_image.get_size() == (6 * cell_width, 2 * cell_height)
    # The padding around a frame, and the empty cells after idle_s's two, are the background
    assert tuple(rows_image.get_at((0, 0)))[:3] == DEMO_BACKGROUND
    assert tuple(rows_image.get_at((3 * cell_width, cell_height // 2)))[:3] == DEMO_BACKGROUND
    flat_image = pygame.image.load(str(flat_path))
    assert flat_image.get_size() == (8 * cell_width, cell_height)


def test_zoom_refuses_a_selection_naming_nothing(tmp_path, run_art_tool):
    """An animation the owl lacks, or a frame past its end, is refused by name; nothing written."""
    output = tmp_path / 'zoom.png'

    unknown_code, unknown_printed = run_art_tool(
        triage.main, 'zoom', 'hertz', 'swim_s', '--output', str(output)
    )
    past_code, past_printed = run_art_tool(
        triage.main, 'zoom', 'hertz', 'idle_s:99', '--output', str(output)
    )

    assert unknown_code == ExitCode.UNUSABLE_INPUT, unknown_printed
    assert "'swim_s'" in unknown_printed
    assert past_code == ExitCode.UNUSABLE_INPUT, past_printed
    assert "idle_s: no frame '99'" in past_printed
    assert not output.exists()


def with_top_contact(*, text: str, namespace: str, glyph: str) -> str:
    """Return a sprite file with ``glyph`` mid-way along the top row of one animation's frames.

    The owls' frames hold all they draw with a clear pixel all round, so a test of what touches
    the frame's sides plants the contact itself.

    Returns:
        The planted file's text.

    """
    start = text.index(f'namespace = "{namespace}"\nframe_interval')
    end = text.find('[[animation]]', start)
    end = len(text) if end < 0 else end
    marker = 'pixels = """\n'
    pieces = []
    position = 0
    found = text.find(marker, start)
    while 0 <= found < end:
        first_row = found + len(marker)
        middle = first_row + (text.index('\n', first_row) - first_row) // 2
        pieces.append(text[position:middle] + glyph)
        position = middle + 1
        found = text.find(marker, first_row)
    return ''.join(pieces) + text[position:]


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


def test_check_finds_planted_side_contact_repeats_and_a_missing_animation(tmp_path, run_art_tool):
    """The shipped owl passes; the same owl with defects planted is reported, each by frame."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    planted_path = tmp_path / 'hertz.toml'
    planted_path.write_text(plant_defects(text=text), encoding='utf-8')

    clean_code, clean_printed = run_art_tool(triage.main, 'check', 'hertz', '--animation', 'walk_s')
    planted_code, planted_printed = run_art_tool(
        triage.main, 'check', 'hertz', '--sprite', str(planted_path), '--animation', 'walk_s'
    )

    assert clean_code == ExitCode.SUCCESS, clean_printed
    assert 'hertz: 0 problems' in clean_printed
    assert planted_code == ExitCode.UNUSABLE_INPUT, planted_printed
    assert 'hertz: walk_s frame 1: solid pixels on left' in planted_printed
    assert 'hertz: missing animation emote_idea' in planted_printed
    assert 'hertz: 2 problems' in planted_printed


def test_check_reports_a_repeated_frame_and_takes_soft_glyphs(tmp_path, run_art_tool):
    """A frame equal to the one before is reported; ``--soft`` lets a glyph touch the sides."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    start = text.index('namespace = "walk_s"\nframe_interval')
    frame_zero = text.index('pixels = """\n', start) + len('pixels = """\n')
    frame_zero_end = text.index('"""', frame_zero)
    frame_one = text.index('pixels = """\n', frame_zero_end) + len('pixels = """\n')
    frame_one_end = text.index('"""', frame_one)
    repeated = text[:frame_one] + text[frame_zero:frame_zero_end] + text[frame_one_end:]
    planted_path = tmp_path / 'repeated.toml'
    planted_path.write_text(
        with_top_contact(text=repeated, namespace='walk_s', glyph='o'), encoding='utf-8'
    )
    arguments = ('check', 'hertz', '--sprite', str(planted_path), '--animation', 'walk_s')

    repeated_code, repeated_printed = run_art_tool(triage.main, *arguments)
    top_code, top_printed = run_art_tool(triage.main, *arguments, '--sides', 'top')
    soft_code, soft_printed = run_art_tool(
        triage.main, *arguments, '--sides', 'top', '--soft', 'oIH'
    )

    assert repeated_code == ExitCode.UNUSABLE_INPUT, repeated_printed
    assert 'hertz: walk_s frame 1: repeats frame 0' in repeated_printed
    # The planted outline pixel on the top row of every walk_s frame: solid unless ``o`` is soft
    assert 'walk_s frame 0: solid pixels on top' in top_printed, top_code
    assert 'solid pixels' not in soft_printed, soft_code


def test_check_reports_a_glyph_outside_the_brief_and_a_color_close_to_the_key(
    tmp_path, run_art_tool
):
    """A color ``!`` (not one of the brief's 64 characters) near magenta is reported twice."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    planted_path = tmp_path / 'planted.toml'
    planted_path.write_text(
        text + '\n[colors."!"]\nred = 250\ngreen = 10\nblue = 240\n', encoding='utf-8'
    )

    exit_code, printed = run_art_tool(
        triage.main, 'check', 'hertz', '--sprite', str(planted_path), '--animation', 'walk_s'
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert "glyph '!' is not one of the brief's 64 characters" in printed
    assert "glyph '!' (250, 10, 240) is close to the magenta key" in printed
    assert 'hertz: 2 problems' in printed


# An owl (planted as spill) on a 32x32 frame, its wing and shadow spilling past the frame's
# right side and bottom, a pixel on its top row: what the 33 owls did until their frames grew
# on 2026-11-24
SPILL_OWL = """
from mascot_demo_art.drawing.canvas import Canvas, CanvasSettings
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

FRAME = OwlFrame(width=32, height=32)
SETTINGS = CanvasSettings(frame=FRAME, transparency_key=TRANSPARENCY_KEY)


def draw_wing(canvas):
    canvas.line(start=(20, 10), end=(34, 10), glyph='a')


def draw_shadow(canvas):
    canvas.line(start=(10, 33), end=(14, 33), glyph='a')
"""
SPILL_LOCOMOTION = """
from mascot_demo_art.drawing.canvas import Canvas
from mascot_demo_art.owls.spill.owl import SETTINGS, draw_shadow, draw_wing


def animations():
    canvas = Canvas(settings=SETTINGS)
    draw_wing(canvas)
    draw_shadow(canvas)
    canvas.paint(x=5, y=0, glyph='a')
    return [('walk_s', 0.1, [canvas.rows()])]
"""
SPILL_CHARACTER = """
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, DrawingModule, OwlCharacter
from mascot_demo_art.owls.spill import locomotion, owl

CHARACTER = OwlCharacter(
    stem='spill',
    frame=owl.FRAME,
    palette={TRANSPARENCY_KEY: (255, 0, 255, 255), 'a': (0, 0, 0, 255)},
    transparency_key=TRANSPARENCY_KEY,
    modules=(DrawingModule(name='locomotion', animations=locomotion.animations),),
)
"""


def plant_spill(*, planted_owls, plant, tmp_path, run_art_tool, mocker) -> Path:
    """Plant the ``spill`` owl and build its sprite file (the roster gives it a name to show).

    Returns:
        The sprite file.

    """
    mocker.patch.object(owl_sprite, 'display_name', return_value='Spill')
    plant(
        folder=planted_owls,
        name='spill',
        modules={'owl': SPILL_OWL, 'locomotion': SPILL_LOCOMOTION, 'character': SPILL_CHARACTER},
    )
    sprite = tmp_path / 'spill.toml'
    exit_code, printed = run_art_tool(build.main, 'spill', '--output', str(sprite))
    assert exit_code == ExitCode.SUCCESS, printed
    return sprite


def test_clip_reports_edges_and_dropped_paints_by_the_function_that_drew_them(
    planted_owls, plant, tmp_path, run_art_tool, mocker
):
    """A wing and a shadow spilling past the frame: reported per drawing function and side."""
    sprite = plant_spill(
        planted_owls=planted_owls,
        plant=plant,
        tmp_path=tmp_path,
        run_art_tool=run_art_tool,
        mocker=mocker,
    )

    exit_code, printed = run_art_tool(triage.main, 'clip', 'spill', '--sprite', str(sprite))

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'spill: edge right: 1 frames touch it (walk_s)' in printed
    assert 'spill: edge top: 1 frames touch it (walk_s)' in printed
    assert (
        'spill: dropped 8 paints in locomotion:animations: past right 3, bottom 2 '
        '(by owl:draw_shadow, owl:draw_wing)'
    ) in printed
    assert 'spill: 8 paints dropped off the canvas' in printed


def test_a_margin_draws_what_the_frame_drops_and_measures_it(
    planted_owls, plant, tmp_path, run_art_tool, mocker
):
    """With a 4-pixel margin nothing is dropped, and the frames hold more than the frame."""
    sprite = plant_spill(
        planted_owls=planted_owls,
        plant=plant,
        tmp_path=tmp_path,
        run_art_tool=run_art_tool,
        mocker=mocker,
    )

    exit_code, printed = run_art_tool(
        triage.main, 'clip', 'spill', '--sprite', str(sprite), '--margin', '4'
    )

    # The shipped file still touches its edges: a finding
    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'spill: 0 paints dropped off the canvas' in printed
    assert (
        'spill: with a 4-pixel margin, the frames hold x 5..34, y 0..33 '
        '(the 32x32 frame is x 0..31, y 0..31)'
    ) in printed


# How far the invariant below grows each owl's canvas past its frame
GROWN_BY = 6
# Every owl's stem, as the demo ships it
SHIPPED_OWLS = sorted(path.stem for path in SPRITES_DIRECTORY.glob('*.toml'))


@pytest.mark.parametrize('owl', SHIPPED_OWLS)
def test_every_owls_frame_holds_everything_it_draws(owl, run_art_tool):
    """The invariant the frames were grown for: no paint dropped and no frame touching a side.

    ``triage clip`` builds the owl from its drawing code with the recorder on (every paint off
    the frame is counted) and reads the shipped file's edges: nothing in either, for every owl.
    And with a margin the frames hold exactly what they hold without one: nothing is drawn past
    the frame, and growing the canvas changes nothing in it (the eight clamps are fixed).
    """
    exit_code, printed = run_art_tool(triage.main, 'clip', owl)
    character = load_character(stem=owl)
    plain = measure_owl(character=character)
    grown = measure_owl(character=character, margin=GROWN_BY)
    built = collect_animations(character=character)[0]
    with measure_canvas(drawing_modules=frozenset(), margin=GROWN_BY):
        grown_animations = collect_animations(character=character)[0]

    assert exit_code == ExitCode.SUCCESS, printed
    assert printed == f'{owl}: 0 paints dropped off the canvas\n'
    assert plain.extent == grown.extent
    assert grown.dropped == ()
    # Inside the frame, the grown canvas draws every pixel the frame does
    cropped = [
        (
            name,
            interval,
            [[row[GROWN_BY:-GROWN_BY] for row in rows[GROWN_BY:-GROWN_BY]] for rows in frames],
        )
        for name, interval, frames in grown_animations
    ]
    assert cropped == built
    extent = grown.extent
    assert extent is not None
    low_x, high_x, low_y, high_y = character.frame.bounds()
    # One clear pixel all round: the frame is the drawn extent padded, never cut by it
    assert low_x < extent.left
    assert extent.right < high_x - 1
    assert low_y < extent.top
    assert extent.bottom < high_y - 1


def key_owl(*, stem: str, animations, palette=None, frame=SQUARE_FRAME) -> OwlCharacter:
    """Return a one-module owl drawing ``animations`` (its key is the engine's key glyph).

    Returns:
        The owl.

    """
    return OwlCharacter(
        stem=stem,
        frame=frame,
        palette=palette or {TRANSPARENCY_KEY: (255, 0, 255, 255), 'a': (0, 0, 0, 255)},
        transparency_key=TRANSPARENCY_KEY,
        modules=(DrawingModule(name='idle', animations=animations),),
    )


def test_an_owl_whose_canvas_has_no_bounds_hook_is_refused_not_reported_clean():
    """An unhooked owl would drop paints silently: measuring it is refused by name."""

    def animations():
        return [('idle_s', 0.1, [[TRANSPARENCY_KEY * 32 for _ in range(32)]])]

    with pytest.raises(ClipError, match=r'unhooked: its canvas keeps no canvas_bounds\.GlyphGrid'):
        measure_owl(character=key_owl(stem='unhooked', animations=animations))


@pytest.mark.parametrize(
    ('margin', 'expected'),
    [
        # The frame: the ellipse's right half, and its left half is simply not on the canvas
        (0, (-3, 0, 0)),
        # A margin draws the part past the edge, so the measurement sees the fill overflow
        (4, (-6, 0, 0)),
    ],
)
def test_a_fill_past_the_frame_edge_is_drawn_into_the_margin_and_measured(margin, expected):
    """A shape filled over the canvas's own bounds overflows into the margin, where clip sees it.

    One ellipse filled by Grimwire's own fill_ellipse, centered on its frame's left edge (x -3:
    its 38-pixel frame pads the figure by 3; radius 3, so it reaches x -6). A fill looping over a
    size of its own (``range(SIZE)``) would stop at the frame and report the shape as fitting.
    """
    frame_left = -GRIMWIRE_FRAME.figure_left

    def animations():
        canvas = new_canvas('s')
        ellipse = Ellipse(center_x=frame_left, center_y=16, radius_x=3, radius_y=3)
        fill_ellipse(canvas, ellipse, 'a')
        return [('idle_s', 0.1, [canvas.layers['body'].rows(empty=TRANSPARENCY_KEY)])]

    measurement = measure_owl(
        character=key_owl(stem='fill', animations=animations, frame=GRIMWIRE_FRAME), margin=margin
    )

    extent = measurement.extent
    assert extent is not None
    assert (extent.left, extent.right, len(measurement.dropped)) == expected


@pytest.mark.parametrize(
    ('margin', 'expected'),
    [
        # An even margin: the cells fill the grown canvas, -2 to 33
        (2, (-2, 33, -2, 33)),
        # An odd margin: the canvas is -3 to 34, but its whole 2x2 cells are -2 to 33
        (3, (-2, 33, -2, 33)),
        (5, (-4, 35, -4, 35)),
    ],
)
def test_a_cell_owls_extent_is_placed_by_its_first_whole_cell(margin, expected):
    """Byte's 2x2 cells: an odd margin's frames start at the first whole cell, not at -margin.

    The owl paints the first and the last whole cell the grown canvas holds, so its frames reach
    exactly those cells' outer pixels.
    """
    cell_pixels = 2

    def animations():
        grid = GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME, cell_pixels=cell_pixels)
        grid.set(x=grid.low_x, y=grid.low_y, glyph='a')
        grid.set(x=grid.high_x - 1, y=grid.high_y - 1, glyph='a')
        frame = [
            ''.join(glyph * cell_pixels for glyph in row)
            for row in grid.rows()
            for _ in range(cell_pixels)
        ]
        return [('idle_s', 0.1, [frame])]

    extent = measure_owl(
        character=key_owl(stem='cells', animations=animations), margin=margin
    ).extent

    assert extent is not None
    assert (extent.left, extent.right, extent.top, extent.bottom) == expected


def test_grids_that_start_at_different_pixels_are_refused_not_guessed():
    """A pixel grid and a 2x2-cell grid start at -3 and -2 at margin 3: placement is ambiguous."""

    def animations():
        GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME, cell_pixels=2)
        return [('idle_s', 0.1, [GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME).rows()])]

    with pytest.raises(
        ClipError, match=r'mixed: its canvases start at different pixels \[\(-3, -3\), \(-2, -2\)\]'
    ):
        measure_owl(character=key_owl(stem='mixed', animations=animations), margin=3)


def test_an_owl_that_draws_nothing_has_no_extent_and_no_margin_line():
    """A frame of the key alone holds no pixel: no extent, so no margin line is reported."""

    def animations():
        return [('idle_s', 0.1, [GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME).rows()])]

    measurement = measure_owl(character=key_owl(stem='empty', animations=animations), margin=2)

    assert measurement == ClipMeasurement(dropped=(), extent=None)
    assert drop_report(measurement=measurement, margin=2, frame=SQUARE_FRAME) == []


# Every owl package in owls/
EVERY_OWL = sorted(path.parent.name for path in OWLS_DIRECTORY.glob('*/__init__.py'))


def test_every_owl_package_is_found():
    """The owl scan sees the 33 owls, so the measurement test below covers each one."""
    assert len(EVERY_OWL) == len(list(SPRITES_DIRECTORY.glob('*.toml')))


@pytest.mark.parametrize('owl', EVERY_OWL)
def test_measuring_at_no_margin_draws_the_frames_a_build_draws(owl):
    """Each owl is hooked, and the recorder only records: measured frames equal a build's."""
    character = load_character(stem=owl)
    plain = collect_animations(character=character)

    with measure_canvas(drawing_modules=frozenset(), margin=0) as measurement:
        measured = collect_animations(character=character)

    assert measured == plain
    assert measurement.canvases_made > 0


# The owls whose CHARACTER offers a pose preview (``triage pose``)
POSE_OWLS = ('cantrip', 'farad', 'retort', 'tempest')


def test_the_pose_owls_are_every_owl_with_a_pose_preview():
    """POSE_OWLS is every owl whose CHARACTER has a pose_preview, so each is drawn below."""
    with_preview = {owl for owl in EVERY_OWL if load_character(stem=owl).pose_preview is not None}

    assert with_preview == set(POSE_OWLS)


@pytest.mark.parametrize('owl', POSE_OWLS)
def test_each_pose_preview_draws_its_default_pose_facing_every_direction(owl):
    """A pose preview's default pose draws a full frame of the owl's glyphs in each direction."""
    character = load_character(stem=owl)
    preview = character.pose_preview
    assert preview is not None
    pose = preview.pose_class()

    frames = {direction: preview.draw(direction, pose) for direction in DIRECTIONS}

    for direction, rows in frames.items():
        assert len(rows) == character.frame.height, direction
        assert all(len(row) == character.frame.width for row in rows), direction
        assert {glyph for row in rows for glyph in row} <= set(character.palette), direction
        # Something of the owl is drawn, not only the key
        assert any(glyph != character.transparency_key for row in rows for glyph in row)
    # Facing another way draws another frame
    assert frames['e'] != frames['w']


# Tempest's brief: idles of four to six frames, walks and flights of six, emotes of six to eight
TEMPEST_FRAME_COUNTS = ('idle=4-6', 'walk=6', 'fly=6', 'emote_=6-8')


def test_frame_counts_inside_their_ranges_report_nothing_and_outside_name_each_animation(
    run_art_tool,
):
    """Tempest holds its brief's counts; ``idle=5`` names exactly its idles of another count."""
    count_arguments = [part for rule in TEMPEST_FRAME_COUNTS for part in ('--frame-count', rule)]

    _code, brief_printed = run_art_tool(triage.main, 'check', 'tempest', *count_arguments)
    _narrow_code, narrow_printed = run_art_tool(
        triage.main, 'check', 'tempest', '--frame-count', 'idle=5'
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


def test_a_frame_count_that_is_not_a_name_and_a_range_is_refused(run_art_tool):
    """``--frame-count idle`` (no range) and ``idle=four`` stop at the command line."""
    no_range_code, no_range_printed = run_art_tool(
        triage.main, 'check', 'tempest', '--frame-count', 'idle'
    )
    words_code, words_printed = run_art_tool(
        triage.main, 'check', 'tempest', '--frame-count', 'idle=four'
    )

    assert no_range_code == ExitCode.ARGUMENT_PARSER_ERROR, no_range_printed
    assert words_code == ExitCode.ARGUMENT_PARSER_ERROR, words_printed
    assert 'NAME=LEAST or NAME=LEAST-MOST' in no_range_printed


def test_pose_draws_one_cell_per_direction_and_a_set_field_changes_the_pose(tmp_path, run_art_tool):
    """``pose farad s e`` is one row of two cells; ``--set beak_open=2`` changes the drawing."""
    default_path = tmp_path / 'default.png'
    changed_path = tmp_path / 'changed.png'
    every_path = tmp_path / 'every.png'

    default_code, default_printed = run_art_tool(
        triage.main, 'pose', 'farad', 's', 'e', '--output', str(default_path)
    )
    changed_code, changed_printed = run_art_tool(
        triage.main,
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
    every_code, every_printed = run_art_tool(
        triage.main, 'pose', 'farad', '--output', str(every_path)
    )

    assert default_code == ExitCode.SUCCESS, default_printed
    assert changed_code == ExitCode.SUCCESS, changed_printed
    assert every_code == ExitCode.SUCCESS, every_printed
    default_size, default_pixels = read_png(default_path)
    changed_size, changed_pixels = read_png(changed_path)
    cell_width, cell_height = zoom_cell(frame=FARAD_FRAME)
    assert default_size == changed_size == (2 * cell_width, cell_height)
    assert default_pixels != changed_pixels
    assert read_png(every_path)[0] == (8 * cell_width, cell_height)


def test_pose_draws_the_frame_the_owls_own_drawing_gives(tmp_path, run_art_tool):
    """A pose's cell holds exactly the rows the owl's pose_preview draws for that direction."""
    output = tmp_path / 'pose.png'
    exit_code, printed = run_art_tool(
        triage.main, 'pose', 'tempest', 'n', '--set', 'shadow=0', '--output', str(output)
    )
    character = load_character(stem='tempest')
    preview = character.pose_preview
    assert preview is not None
    glyphs = ''.join(preview.draw('n', preview.pose_class.model_validate({'shadow': 0})))
    width = character.frame.width

    assert exit_code == ExitCode.SUCCESS, printed
    image = pygame.image.load(str(output))
    # Each sprite pixel is a ZOOM_SCALE square inside the padding; the key is the background
    for index, glyph in enumerate(glyphs):
        x, y = index % width, index // width
        center = (ZOOM_PADDING + x * ZOOM_SCALE + 1, ZOOM_PADDING + y * ZOOM_SCALE + 1)
        is_background = tuple(image.get_at(center))[:3] == DEMO_BACKGROUND
        assert is_background == (glyph == TRANSPARENCY_KEY), (x, y, glyph)


def test_pose_is_refused_for_an_owl_without_a_preview_a_bad_field_and_a_bad_direction(
    tmp_path, run_art_tool
):
    """Hertz offers no pose preview; an unknown field and an unknown direction are named."""
    output = tmp_path / 'pose.png'

    hertz_code, hertz_printed = run_art_tool(triage.main, 'pose', 'hertz', '--output', str(output))
    field_code, field_printed = run_art_tool(
        triage.main, 'pose', 'farad', '--set', 'antlers=3', '--output', str(output)
    )
    direction_code, direction_printed = run_art_tool(
        triage.main, 'pose', 'farad', 'up', '--output', str(output)
    )

    assert hertz_code == ExitCode.UNUSABLE_INPUT, hertz_printed
    assert 'hertz: its CHARACTER has no pose_preview' in hertz_printed
    assert field_code == ExitCode.UNUSABLE_INPUT, field_printed
    assert 'antlers' in field_printed
    assert direction_code == ExitCode.OPTIONS_REFUSED, direction_printed
    assert 'no direction up' in direction_printed
    assert not output.exists()


def test_pose_and_clip_name_an_owl_that_does_not_exist(tmp_path, run_art_tool):
    """An owl stem with no package in owls/ is reported as no owl of that name."""
    pose_code, pose_printed = run_art_tool(
        triage.main, 'pose', 'nosuchowl', '--output', str(tmp_path / 'pose.png')
    )
    clip_code, clip_printed = run_art_tool(
        triage.main, 'clip', 'nosuchowl', '--sprite', str(SPRITES_DIRECTORY / 'hertz.toml')
    )

    assert pose_code == ExitCode.MISSING_INPUT, pose_printed
    assert 'no owl named nosuchowl' in pose_printed
    assert clip_code == ExitCode.MISSING_INPUT, clip_printed
    assert 'no owl named nosuchowl' in clip_printed


# An owl package whose character module imports a module nothing installs
MISSING_DEPENDENCY_CHARACTER = 'import no_such_dependency\n'


@pytest.mark.parametrize('subcommand', ['pose', 'clip'])
def test_a_missing_dependency_of_an_owl_is_not_reported_as_a_missing_owl(
    subcommand, planted_owls, plant, tmp_path, run_art_tool
):
    """A module the owl's own code imports that is missing propagates; it is not "no owl"."""
    plant(folder=planted_owls, name='broken', modules={'character': MISSING_DEPENDENCY_CHARACTER})
    arguments = {
        'pose': ['pose', 'broken', '--output', str(tmp_path / 'pose.png')],
        'clip': ['clip', 'broken', '--sprite', str(SPRITES_DIRECTORY / 'hertz.toml')],
    }[subcommand]

    with pytest.raises(ModuleNotFoundError) as raised:
        triage.main(arguments)

    assert raised.value.name == 'no_such_dependency'


# An owl package whose character module defines no CHARACTER
NO_CHARACTER = 'NAME = "nameless"\n'


def test_clip_and_pose_report_an_owl_package_without_a_character(
    planted_owls, plant, tmp_path, run_art_tool
):
    """An owl package defining no CHARACTER is named, as the build names it: exit 65."""
    plant(folder=planted_owls, name='nameless', modules={'character': NO_CHARACTER})
    sprite = str(SPRITES_DIRECTORY / 'hertz.toml')

    clip_code, clip_output = run_art_tool(triage.main, 'clip', 'nameless', '--sprite', sprite)
    pose_code, pose_output = run_art_tool(
        triage.main, 'pose', 'nameless', '--output', str(tmp_path / 'pose.png')
    )

    message = 'mascot_demo_art.owls.nameless.character defines no CHARACTER (an OwlCharacter)'
    assert clip_code == ExitCode.UNUSABLE_INPUT, clip_output
    assert message in clip_output
    assert pose_code == ExitCode.UNUSABLE_INPUT, pose_output
    assert message in pose_output


# An owl (planted as ``easel``) whose canvas subclasses the shared Canvas under another name; the
# subclass's method paints off the canvas, called by the owl's draw_smudge (both in its owl.py,
# as every owl's canvas is; its idle module draws the frame)
EASEL_OWL = """
from mascot_demo_art.drawing.canvas import Canvas, CanvasSettings
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

SETTINGS = CanvasSettings(frame=OwlFrame(width=32, height=32), transparency_key=TRANSPARENCY_KEY)


class Easel(Canvas):
    def smudge(self):
        self.paint(x=-1, y=3, glyph='a')


def draw_smudge(canvas):
    canvas.smudge()
"""
EASEL_IDLE = """
from mascot_demo_art.owls.easel.owl import SETTINGS, Easel, draw_smudge


def animations():
    canvas = Easel(settings=SETTINGS)
    draw_smudge(canvas)
    return [('idle_s', 0.1, [canvas.rows()])]
"""
# An owl (planted as ``palette``) whose canvas subclass is defined in its drawing module itself
# (idle.py, as an emotes module might): the canvas method that paints off the canvas is in the
# drawing module, and the owl's function that called it, in that module too, painted
PALETTE_IDLE = """
from mascot_demo_art.drawing.canvas import Canvas, CanvasSettings
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

SETTINGS = CanvasSettings(frame=OwlFrame(width=32, height=32), transparency_key=TRANSPARENCY_KEY)


class Palette(Canvas):
    def daub(self):
        self.paint(x=33, y=4, glyph='a')


def draw_daub(canvas):
    canvas.daub()


def animations():
    canvas = Palette(settings=SETTINGS)
    draw_daub(canvas)
    return [('idle_s', 0.1, [canvas.rows()])]
"""


def planted_measurement(*, stem: str) -> ClipMeasurement:
    """Measure a planted owl from its idle module (``mascot_demo_art.owls.<stem>.idle``).

    Returns:
        The measurement.

    """
    idle = importlib.import_module(f'mascot_demo_art.owls.{stem}.idle')
    return measure_owl(character=key_owl(stem=stem, animations=idle.animations))


def test_a_canvas_subclass_of_any_name_is_the_brush_not_the_painter(planted_owls, plant):
    """A shared Canvas subclass's method is skipped: the owl's function that called it painted.

    The class is named ``Easel``, so the fallback check by the name ``Canvas`` (for owls with a
    whole canvas of their own) would not see it.
    """
    plant(folder=planted_owls, name='easel', modules={'owl': EASEL_OWL, 'idle': EASEL_IDLE})

    (paint,) = planted_measurement(stem='easel').dropped

    assert (paint.x, paint.y) == (-1, 3)
    assert paint.painter == 'owl:draw_smudge'
    assert paint.drawn_by == 'idle:animations'


def test_a_canvas_method_in_a_drawing_module_is_skipped_before_the_drawing_module_is_named(
    planted_owls, plant
):
    """A canvas defined in idle.py itself: its method is the brush, not who drew the paint.

    The walk up the stack stops at the first frame in a drawing module; it must first step past
    a canvas method there, or the brush (``idle:daub``) is named as the drawing function and no
    painter is found.
    """
    plant(folder=planted_owls, name='palette', modules={'idle': PALETTE_IDLE})

    (paint,) = planted_measurement(stem='palette').dropped

    assert (paint.x, paint.y) == (33, 4)
    assert paint.painter == 'idle:draw_daub'
    assert paint.drawn_by == 'idle:draw_daub'


def test_a_paint_with_no_owl_or_drawing_module_on_the_stack_is_unattributed():
    """A paint dropped from code outside the owls, with no drawing module, is attributed to none."""
    measurement = CanvasMeasurement(margin=0, drawing_modules=frozenset({'no.such.module'}))

    measurement.record(x=-1, y=0, caller=None)
    with measure_canvas(drawing_modules=frozenset({'no.such.module'})) as measured:
        GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME).set(x=40, y=0, glyph='a')

    (unattributed,) = measurement.dropped
    assert (unattributed.drawn_by, unattributed.painter) == (UNATTRIBUTED, UNATTRIBUTED)
    (from_a_test,) = measured.dropped
    assert (from_a_test.drawn_by, from_a_test.painter) == (UNATTRIBUTED, UNATTRIBUTED)


def test_dropped_paints_are_grouped_by_drawing_function_and_name_three_painters():
    """Each line counts a function's paints and how far past each side; four painters show three."""
    area = DroppedArea(
        drawn_by='idle:animations',
        count=5,
        past_left=2,
        past_right=0,
        past_top=0,
        past_bottom=1,
        painters=('owl:draw_wing', 'owl:draw_tail', 'owl:draw_shadow', 'owl:draw_halo'),
    )
    measurement = ClipMeasurement(
        dropped=(), extent=DrawnExtent(left=-2, right=31, top=0, bottom=32)
    )

    line = describe_area(area=area)

    assert line == (
        'dropped 5 paints in idle:animations: past left 2, bottom 1 '
        '(by owl:draw_wing, owl:draw_tail, owl:draw_shadow and 1 more)'
    )
    assert drop_report(measurement=measurement, margin=0, frame=SQUARE_FRAME) == []
    assert drop_report(measurement=measurement, margin=2, frame=OwlFrame(width=36, height=34)) == [
        (
            'with a 2-pixel margin, the frames hold x -2..31, y 0..32 '
            '(the 36x34 frame is x -2..33, y -1..32)'
        )
    ]


def test_dropped_paints_are_measured_from_the_owls_frame_not_the_figure():
    """A 36x34 frame runs from -2 to 33 across and -1 to 32 down: distances count from there."""
    frame = OwlFrame(width=36, height=34)
    with measure_canvas(drawing_modules=frozenset()) as measurement:
        grid = GlyphGrid(fill=TRANSPARENCY_KEY, frame=frame)
        for x, y in ((-5, 0), (35, 0), (0, -2), (0, 36), (33, 32)):
            grid.set(x=x, y=y, glyph='a')

    (area,) = dropped_areas(dropped=measurement.dropped, frame=frame)

    assert grid.get(x=33, y=32) == 'a'
    assert (area.past_left, area.past_right, area.past_top, area.past_bottom) == (3, 2, 1, 4)
    assert area.count == 4


def test_the_eight_clamps_are_fixed_at_the_grown_look():
    """Each clamp is a constant from the grown-look bounds, -16 to 48, never the canvas's bounds.

    The owner chose the look these eight owls have on a canvas grown 16 pixels past the figure
    (2026-11-24); the clamps keep it on any frame. The values, in the drawing code's coordinates
    (the figure 0 to 31), are pinned here; that the owls draw the same on a bigger canvas is
    test_every_owls_frame_holds_everything_it_draws.
    """
    assert (GROWN_LOOK_LOW, GROWN_LOOK_HIGH) == (-16, 48)
    assert pytest.approx((-12.6, 44.6, -13.5, 46.0)) == ohm_parts.WING_AREA
    assert (
        qubit_parts.WING_AREA_LEFT,
        qubit_parts.WING_AREA_RIGHT,
        qubit_parts.WING_AREA_TOP,
        qubit_parts.WING_AREA_BOTTOM,
    ) == (-14.0, 45.5, -14.0, 45.0)
    assert qubit_parts.clamp_to_wing_area((-99.0, 99.0)) == (-14.0, 45.0)
    assert (kelvin_owl.STAMP_MARGIN, cinder_owl.FLAME_TOPMOST_ROW) == (2, -15)
    assert (puca_owl.TOP_ROW, strix_owl.TUFT_TOP_ROW, strix_owl.GLITCH_MARGIN) == (-15, -15, 2)
    assert farad_owl.VENT_TAB_TOP_ROW == -16
    assert (wyrd_owl.THREAD_LEFT, wyrd_owl.THREAD_RIGHT) == (-15, 46)
    assert (wyrd_owl.THREAD_TOP, wyrd_owl.THREAD_BOTTOM) == (-16, 45)


def test_a_cell_grid_refuses_a_frame_that_is_not_whole_cells():
    """Byte's 2x2 cells need a frame of whole cells: a 34x34 frame (figure at 1, 1) is refused."""
    with pytest.raises(ValueError, match='a 34x34 frame is not whole 2-pixel cells'):
        GlyphGrid(fill=TRANSPARENCY_KEY, frame=OwlFrame(width=34, height=34), cell_pixels=2)


def test_a_glyph_grid_bounds_every_paint_and_records_only_while_measured():
    """The frame normally, grown by the margin while measured; drops recorded only then."""
    plain = GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME)
    plain.set(x=0, y=0, glyph='a')
    plain.set(x=31, y=31, glyph='b')
    plain.set(x=-1, y=5, glyph='c')
    plain.set(x=5, y=32, glyph='c')
    with measure_canvas(drawing_modules=frozenset(), margin=2) as measurement:
        grown = GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME)
        grown.set(x=-2, y=-2, glyph='a')
        grown.set(x=-3, y=0, glyph='c')
        layers = GlyphGrid[str | None](fill=None, frame=SQUARE_FRAME)
        layers.set(x=0, y=0, glyph='z')
    with measure_canvas(drawing_modules=frozenset(), margin=3) as odd_measurement:
        cells = GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME, cell_pixels=2)
        cells.set(x=17, y=0, glyph='c')
    copied = GlyphGrid(fill=TRANSPARENCY_KEY, frame=SQUARE_FRAME)
    copied.copy_from(other=plain)

    assert plain.bounds() == (0, FIGURE_SIZE, 0, FIGURE_SIZE)
    assert plain.rows()[0] == 'a' + TRANSPARENCY_KEY * (FIGURE_SIZE - 1)
    assert plain.rows()[-1] == TRANSPARENCY_KEY * (FIGURE_SIZE - 1) + 'b'
    # The paints off the frame wrapped nowhere: every other row is still the key
    assert plain.rows()[1:-1] == [TRANSPARENCY_KEY * FIGURE_SIZE] * (FIGURE_SIZE - 2)
    assert plain.get(x=-1, y=5) == TRANSPARENCY_KEY
    assert plain.contains(x=31, y=0)
    assert not plain.contains(x=32, y=0)
    assert list(plain.cells())[:3] == [(0, 0), (1, 0), (2, 0)]
    assert grown.bounds() == (-2, FIGURE_SIZE + 2, -2, FIGURE_SIZE + 2)
    assert grown.get(x=-2, y=-2) == 'a'
    # Two-pixel cells hold the cells a 3-pixel margin's canvas (-3 to 35) holds whole: -1 to 17
    assert cells.bounds() == (-1, 17, -1, 17)
    # Off the grown canvas: (-3, 0); nothing before measuring was kept
    assert [(paint.x, paint.y) for paint in measurement.dropped] == [(-3, 0)]
    assert measurement.canvases_made == 2
    # Cell 17 is past the cells' canvas, recorded at its top-left pixel
    assert [(paint.x, paint.y) for paint in odd_measurement.dropped] == [(34, 0)]
    assert layers.rows(empty=TRANSPARENCY_KEY)[-2] == TRANSPARENCY_KEY * (FIGURE_SIZE + 4)
    assert copied.rows() == plain.rows()
    with pytest.raises(ValueError, match='bounds differ'):
        plain.copy_from(other=grown)


def test_a_sheet_groups_other_animations_under_other(tmp_path, run_art_tool):
    """An animation outside idle, walk, fly and the emotes is drawn under its own section."""
    text = (SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8')
    renamed = tmp_path / 'renamed.toml'
    renamed.write_text(text.replace('"emote_idea"', '"dance"'), encoding='utf-8')
    output = tmp_path / 'other.png'

    exit_code, printed = run_art_tool(
        sheet.main, '--sprite', str(renamed), '--animation', 'dance', '--output', str(output)
    )

    assert exit_code == ExitCode.SUCCESS, printed
    assert '  dance: ' in printed
    assert sheet.sheet_rows(animations=[('dance', [])]) == [('Other', None), ('dance', [])]


def test_a_sheet_whose_patterns_pick_no_animation_is_refused(tmp_path, run_art_tool):
    """``--animation swim_`` picks nothing of Hertz: refused by name, nothing written."""
    output = tmp_path / 'sheet.png'

    exit_code, printed = run_art_tool(
        sheet.main, 'hertz', '--animation', 'swim_', '--output', str(output)
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'hertz: no animation is or starts with swim_' in printed
    assert not output.exists()


def test_the_tools_outside_any_checkout_are_refused_by_name(tmp_path, monkeypatch, run_art_tool):
    """Run outside the repository, sheet and triage exit 66 and write nothing."""
    # First: no checkout above tmp_path, or the tools would find it and write the real demo's files
    with pytest.raises(demo_files.DemoNotFoundError):
        demo_files.demo_directory(start=tmp_path)
    monkeypatch.chdir(tmp_path)

    sheet_code, sheet_printed = run_art_tool(sheet.main, 'hertz', '--output', 'sheet.png')
    triage_code, triage_printed = run_art_tool(triage.main, 'check', 'hertz')

    for exit_code, printed in ((sheet_code, sheet_printed), (triage_code, triage_printed)):
        assert exit_code == ExitCode.MISSING_INPUT, printed
        assert 'run the art tools from inside the glitchygames repository' in printed
    assert list(tmp_path.iterdir()) == []


def test_triage_names_a_sprite_file_that_does_not_exist(tmp_path, run_art_tool):
    """``--sprite`` naming no file, or an owl the demo has no file for, exits 66."""
    missing = tmp_path / 'missing.toml'

    sprite_code, sprite_printed = run_art_tool(
        triage.main, 'zoom', 'hertz', '--sprite', str(missing), '--output', str(tmp_path / 'z.png')
    )
    owl_code, owl_printed = run_art_tool(triage.main, 'check', 'nosuchowl')

    assert sprite_code == ExitCode.MISSING_INPUT, sprite_printed
    assert f'no sprite file: {missing}' in sprite_printed
    assert owl_code == ExitCode.MISSING_INPUT, owl_printed
    assert 'nosuchowl.toml' in owl_printed


@pytest.mark.parametrize('background', ['checker', 'light'])
def test_zoom_on_another_background_draws_it_behind_the_frames(background, tmp_path, run_art_tool):
    """``checker`` draws its two grays behind a frame's transparent pixels; ``light`` its color."""
    output = tmp_path / 'zoom.png'

    exit_code, printed = run_art_tool(
        triage.main,
        'zoom',
        'hertz',
        'idle_s:0',
        '--background',
        background,
        '--scale',
        '2',
        '--output',
        str(output),
    )

    assert exit_code == ExitCode.SUCCESS, printed
    image = pygame.image.load(str(output))
    assert image.get_size() == zoom_cell(frame=HERTZ_FRAME, scale=2)
    # The frame's top-left pixel is transparent in every Hertz frame: the background shows
    corner = tuple(image.get_at((ZOOM_PADDING, ZOOM_PADDING)))[:3]
    neighbor = tuple(image.get_at((ZOOM_PADDING + 2, ZOOM_PADDING)))[:3]
    if background == 'checker':
        assert {corner, neighbor} == {triage.CHECKER_DARK, triage.CHECKER_LIGHT}
    else:
        assert corner == neighbor == triage.BACKGROUNDS['light']


def test_zoom_refuses_a_frame_index_that_is_not_a_number(tmp_path, run_art_tool):
    """``idle_s:first`` names no frame: refused by name."""
    exit_code, printed = run_art_tool(
        triage.main, 'zoom', 'hertz', 'idle_s:first', '--output', str(tmp_path / 'zoom.png')
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert "idle_s: no frame 'first'" in printed


def test_a_frame_with_no_pixels_is_skipped_by_check_and_the_edge_report(tmp_path):
    """A frame whose pixels are empty touches no side and repeats nothing.

    With an outline pixel planted on the top row of every walk_s frame, emptying walk_s's frame 0
    takes one frame off the top edge's count and leaves check nothing to say about that frame.
    """
    text = with_top_contact(
        text=(SPRITES_DIRECTORY / 'hertz.toml').read_text(encoding='utf-8'),
        namespace='walk_s',
        glyph='o',
    )
    touching = tmp_path / 'touching.toml'
    touching.write_text(text, encoding='utf-8')
    start = text.index('namespace = "walk_s"\nframe_interval')
    pixels = text.index('pixels = """\n', start) + len('pixels = """\n')
    pixels_end = text.index('"""', pixels)
    emptied = tmp_path / 'emptied.toml'
    emptied.write_text(text[:pixels] + text[pixels_end:], encoding='utf-8')
    shipped_file = sheet_drawing.checked_sprite_file(sprite_path=touching)
    emptied_file = sheet_drawing.checked_sprite_file(sprite_path=emptied)

    problems = triage.frame_problems(
        sprite_file=emptied_file,
        soft=frozenset({TRANSPARENCY_KEY}),
        sides=(Side.TOP,),
        patterns=['walk_s'],
    )

    assert problems
    assert all('walk_s frame 0' not in problem for problem in problems)
    assert top_edge_count(sprite_file=emptied_file) == top_edge_count(sprite_file=shipped_file) - 1


def top_edge_count(*, sprite_file: SpriteFile) -> int:
    """Return how many frames the edge report says touch the top.

    Returns:
        The count.

    """
    (top_line,) = [
        line for line in edge_report(sprite_file=sprite_file) if line.startswith('edge top:')
    ]
    return int(top_line.split()[2])


@pytest.mark.parametrize(
    ('arguments', 'message'),
    [
        (['check', 'hertz', '--sides', 'up'], "'up': sides are left, right, top, bottom"),
        (
            ['pose', 'farad', '--set', 'antlers', '--output', 'pose.png'],
            "'antlers': a field is set as FIELD=VALUE",
        ),
    ],
)
def test_a_side_or_a_field_the_command_line_cannot_read_is_refused(
    arguments, message, run_art_tool
):
    """``--sides up`` and ``--set antlers`` (no value) stop at the command line, naming the rule."""
    exit_code, printed = run_art_tool(triage.main, *arguments)

    assert exit_code == ExitCode.ARGUMENT_PARSER_ERROR, printed
    assert message in printed


def test_a_set_value_is_read_as_json_and_else_as_text():
    """``wing_spread=12`` is a number, ``wings="spread"`` a JSON string, ``mood=sad`` plain text."""
    assert triage.parse_field('wing_spread=12') == ('wing_spread', 12)
    assert triage.parse_field('wings="spread"') == ('wings', 'spread')
    assert triage.parse_field('mood=sad') == ('mood', 'sad')


def test_start_pygame_opens_a_display_only_when_none_is_open(mocker):
    """The tools reuse an open display (a test's); with none they open a one-pixel display."""
    set_display_mode = mocker.patch.object(sheet_drawing, 'set_display_mode')

    sheet_drawing.start_pygame()
    set_display_mode.assert_not_called()
    mocker.patch.object(sheet_drawing, 'display_surface', return_value=None)
    sheet_drawing.start_pygame()

    set_display_mode.assert_called_once_with(size=sheet_drawing.DISPLAY_SIZE)


def test_pose_refuses_setting_the_direction_and_names_the_direction_arguments(
    tmp_path, run_art_tool
):
    """``--set direction=e`` would be ignored (DIRECTION picks the directions): refused, exit 65."""
    output = tmp_path / 'pose.png'

    exit_code, printed = run_art_tool(
        triage.main, 'pose', 'cantrip', 's', '--set', 'direction="e"', '--output', str(output)
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'cantrip: --set direction is refused: the DIRECTION arguments choose' in printed
    assert not output.exists()
