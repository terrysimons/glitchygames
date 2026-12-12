"""Cantrip's drawing options that no shipped frame uses, each drawn and shown to change the owl.

Cantrip offers a pose preview (``triage pose cantrip --set FIELD=VALUE``), so every option its
pose model takes can be asked for: each is drawn here and shown to change the frame. The shipped
frames are rebuilt byte for byte in test_mascot_demo_art.py.
"""

from __future__ import annotations

import numpy as np
import pydantic
import pytest

from glitchygames.exit_codes import ExitCode
from mascot_demo_art import triage
from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owls.cantrip import character, eyes, parts, raycast
from mascot_demo_art.owls.cantrip.canvas import FRAME


def frame(direction: str = 's', **fields: object) -> list[str]:
    """Return Cantrip's preview frame facing ``direction`` for a pose with these fields.

    Returns:
        The rows.

    """
    return character.preview_rows(direction, parts.Pose.model_validate(fields))


@pytest.mark.parametrize('eyes', ['cross', 'dizzy'])
def test_cross_and_dizzy_eyes_draw_their_own_shapes(eyes):
    """``eyes=cross`` and ``eyes=dizzy`` each draw eyes unlike the normal ones and each other."""
    assert frame(eyes=eyes) != frame()
    assert frame(eyes='cross') != frame(eyes='dizzy')


def test_dangling_feet_hang_below_the_body():
    """``feet=dangle`` (a flier's feet) draws feet unlike standing or tucked ones."""
    dangling = frame(feet='dangle')

    assert dangling != frame()
    assert dangling != frame(feet='tuck')


def test_a_sad_lid_slant_draws_the_lids_down_at_the_outer_ends():
    """A sad ``lid_slant`` of -1 lids the eyes in a preview: the frame differs from level lids."""
    sad_changes = frame(lid_slant=-1.0) != frame()

    assert sad_changes


def changed_pixels(first: list[str], second: list[str]) -> int:
    """Return how many pixels two frames differ in.

    Returns:
        The count.

    """
    return sum(
        first_glyph != second_glyph
        for first_row, second_row in zip(first, second, strict=True)
        for first_glyph, second_glyph in zip(first_row, second_row, strict=True)
    )


def test_blush_shows_only_on_a_cheek_facing_the_viewer():
    """Facing, both cheeks blush; side on, only the near one; from behind, neither."""
    facing = changed_pixels(frame(blush=1), frame())
    side_on = changed_pixels(frame('e', blush=1), frame('e'))
    behind = changed_pixels(frame('n', blush=1), frame('n'))

    assert facing > side_on > behind == 0


def test_no_shadow_draws_no_ground_shadow():
    """``shadow=0`` (high in the air) draws no shadow: the frame differs from the default."""
    assert frame(shadow=0.0) != frame()


def test_a_pixel_off_the_canvas_belongs_to_no_part():
    """A cast's part lookup off the canvas is no part, not the pixel a negative index wraps to."""
    canvas = GlyphGrid(fill=parts.KEY, frame=FRAME)
    low_x, high_x, low_y, high_y = canvas.bounds()
    identity = np.zeros((high_y - low_y, high_x - low_x), dtype=np.int64)

    assert raycast.part_index_at(identity, canvas, column=low_x - 1, row=low_y) == raycast.NO_PART
    assert raycast.part_index_at(identity, canvas, column=low_x, row=low_y) == 0


def test_triage_pose_draws_cross_eyes_and_refuses_an_unknown_style(tmp_path, run_art_tool):
    """``pose cantrip --set eyes=cross`` draws (0) another frame; ``eyes=nosuch`` exits 65."""
    plain = tmp_path / 'plain.png'
    crossed = tmp_path / 'crossed.png'
    refused = tmp_path / 'refused.png'

    plain_code, plain_output = run_art_tool(
        triage.main, 'pose', 'cantrip', 's', '--output', str(plain)
    )
    cross_code, cross_output = run_art_tool(
        triage.main, 'pose', 'cantrip', 's', '--set', 'eyes=cross', '--output', str(crossed)
    )
    refused_code, refused_output = run_art_tool(
        triage.main, 'pose', 'cantrip', 's', '--set', 'eyes=nosuch', '--output', str(refused)
    )

    assert plain_code == ExitCode.SUCCESS, plain_output
    assert cross_code == ExitCode.SUCCESS, cross_output
    assert crossed.read_bytes() != plain.read_bytes()
    assert refused_code == ExitCode.UNUSABLE_INPUT, refused_output
    assert 'eyes' in refused_output
    assert not refused.exists()


def test_an_unknown_style_is_refused():
    """Feet or an eye style Cantrip does not draw is refused, never drawn as another."""
    for field, value in (('feet', 'skate'), ('eyes', 'nosuch')):
        with pytest.raises(pydantic.ValidationError):
            parts.Pose.model_validate({field: value})


def test_a_cheek_turned_away_gets_no_blush_even_beside_a_visible_eye():
    """Facing north, the far cheek's blush is left off: drawn directly, it paints nothing.

    In a frame, a cheek turned away also hides its eye, which skips the blush first; drawing the
    blush alone shows its own facing check.
    """
    pose = parts.Pose(direction='n', blush=1)
    _parts, _stars, head_center = parts.build_parts(pose)
    canvas = GlyphGrid(fill=parts.KEY, frame=FRAME)

    eyes.draw_blush(
        canvas, side=1, pose=pose, renderer=raycast.Renderer(pose), head_center=head_center
    )

    assert canvas.rows() == GlyphGrid(fill=parts.KEY, frame=FRAME).rows()
