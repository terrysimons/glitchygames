"""Farad's drawing options no emote of the demo uses: in this process and through ``triage pose``.

The build covers what Farad's sprite file draws; these draw what its drawing code also offers a
pose (Farad has a pose preview, so ``triage pose farad --set FIELD=VALUE`` reaches each) or a
future emote: the profile beak and its open gape, no shadow, and its style fields.
"""

from __future__ import annotations

import itertools

import pygame
import pytest

from glitchygames.exit_codes import ExitCode
from mascot_demo_art import triage
from mascot_demo_art.owls.farad import owl


def blank_canvas() -> owl.Canvas:
    """Return an empty Farad canvas.

    Returns:
        The canvas.

    """
    return owl.Canvas(settings=owl.CANVAS_SETTINGS)


def painted(canvas: owl.Canvas) -> int:
    """Return how many pixels of a canvas are not the key.

    Returns:
        The count.

    """
    return sum(glyph != owl.KEY for row in canvas.rows() for glyph in row)


def beak_pixels_as_the_head_turns(*, beak_open: int) -> list[int]:
    """Return the pixels the beak paints at each head yaw from 0 to 90 degrees, runs merged.

    Returns:
        The counts, one per run of equal counts.

    """
    pose = owl.Pose(beak_open=beak_open)
    radius, height = owl.can_dimensions(pose)
    can = owl.CanShape(center_x=owl.CENTER_X, top=owl.TOP_Y, radius=radius, height=height)
    counts = []
    for yaw in range(0, 91, 5):
        canvas = blank_canvas()
        owl.draw_beak(canvas, head_yaw=yaw, pose=pose, can=can)
        counts.append(painted(canvas))
    return [count for count, _ in itertools.groupby(counts)]


def test_the_beak_turns_from_a_hooked_beak_to_a_wedge_and_a_longer_one_in_profile():
    """5 pixels facing, a 4-pixel wedge turned, 5 with the profile tip, then hidden."""
    assert beak_pixels_as_the_head_turns(beak_open=0) == [5, 4, 5, 0]


def test_an_open_beak_shows_its_gape_from_the_front_and_in_profile():
    """Two rows open add the gape at every turn the beak shows: 11, 8, then 9 pixels."""
    assert beak_pixels_as_the_head_turns(beak_open=2) == [11, 8, 9, 0]


def test_a_shadow_too_small_to_see_is_not_drawn():
    """At scale 0 the shadow paints nothing; at full scale it paints the ground."""
    nothing = blank_canvas()
    full = blank_canvas()

    owl.draw_shadow(nothing, center_x=owl.SHADOW_CENTER_X, scale=0.0)
    owl.draw_shadow(full, center_x=owl.SHADOW_CENTER_X, scale=1.0)

    assert painted(nothing) == 0
    assert painted(full) > 0


def read_pixels(path) -> bytes:
    """Return a PNG's pixels as RGBA bytes.

    Returns:
        The pixels.

    """
    return pygame.image.tobytes(pygame.image.load(str(path)), 'RGBA')


@pytest.mark.parametrize(
    ('fields', 'changed_by'),
    [
        # The head turned 70 degrees from the south view shows the profile beak; open, its gape
        (['head_turn=70'], ['head_turn=70', 'beak_open=2']),
        # A head turned 60 degrees shows the shorter wedge; open, its gape
        (['head_turn=60'], ['head_turn=60', 'beak_open=2']),
        # No shadow
        ([], ['shadow=0']),
        # The sockets left blank for a module's own eyes
        ([], ['eye_mode="stamp"']),
    ],
)
def test_a_pose_preview_field_changes_the_drawing(fields, changed_by, tmp_path, run_art_tool):
    """Each ``--set`` the preview takes is drawn: the picture differs from the pose without it."""
    pictures = []
    for name, assignments in (('before', fields), ('after', changed_by)):
        output = tmp_path / f'{name}.png'
        arguments = [part for field in assignments for part in ('--set', field)]
        exit_code, printed = run_art_tool(
            triage.main, 'pose', 'farad', 's', *arguments, '--output', str(output)
        )
        assert exit_code == ExitCode.SUCCESS, printed
        pictures.append(read_pixels(output))

    before, after = pictures
    assert before != after


@pytest.mark.parametrize('field', ['wings="tucked"', 'eye_mode="blink"'])
def test_an_unknown_style_is_refused_not_drawn(field, tmp_path, run_art_tool):
    """A wing style or eye mode Farad does not have stops ``pose`` with exit 65, nothing written."""
    output = tmp_path / 'pose.png'

    exit_code, printed = run_art_tool(
        triage.main, 'pose', 'farad', '--set', field, '--output', str(output)
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'farad: no such pose' in printed
    assert not output.exists()
