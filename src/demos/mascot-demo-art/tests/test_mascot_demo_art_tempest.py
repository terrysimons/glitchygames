"""Tempest's drawing code: what its pose preview or an emote can ask for beyond the shipped frames.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the
shipped animations never ask for (an unfinished frame, no shadow, lightning over rows with no
body, an emote with nothing extra, a chord hint along a part's axis) and check it shows, or is
the stated result.
"""

from __future__ import annotations

import numpy as np
import pytest

from glitchygames.exit_codes import ExitCode
from mascot_demo_art import triage
from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owls.tempest import parts
from mascot_demo_art.owls.tempest.parts import Pose, draw, emote_rows, owl_rows


def test_an_unfinished_frame_has_no_outline_shadow_or_lightning():
    """``draw(finish=False)`` leaves the outline, the shadow and the crackle to the caller."""
    unfinished, origin = draw('s', Pose(), finish=False)
    finished, finished_origin = draw('s', Pose())

    assert origin == finished_origin
    assert unfinished.rows() != finished.rows()
    # The outline is 'o' around the silhouette (the eyes hold a few 'o' of their own)
    assert ''.join(unfinished.rows()).count('o') < ''.join(finished.rows()).count('o')


def test_no_shadow_draws_no_ground_shadow():
    """``shadow=0`` leaves the ground shadow out."""
    assert owl_rows('s', Pose(shadow=0.0)) != owl_rows('s')


def test_lightning_over_rows_with_no_body_draws_nothing():
    """The crackle starts at the silhouette's edge: on an empty canvas it finds none."""
    canvas = parts.Canvas(GlyphGrid(fill=parts.KEY, frame=parts.FRAME))
    empty = canvas.rows()

    parts.crackle(canvas, origin=(parts.ORIGIN_X, parts.ORIGIN_Y), pose=Pose())

    assert canvas.rows() == empty


def test_an_emote_with_nothing_extra_is_the_front_facing_owl():
    """``emote_rows`` with no extras draws the plain front-facing owl."""
    assert emote_rows(Pose()) == owl_rows('s')


def test_a_chord_hint_along_the_axis_still_gives_an_orthonormal_frame():
    """A hint along the long axis leaves no chord: the x axis is made perpendicular instead."""
    frame = parts.frame_from_axes(
        long_axis=np.array([0.0, 0.0, 2.0]), hint=np.array([0.0, 0.0, 1.0])
    )

    assert np.allclose(frame.T @ frame, np.eye(3))
    assert np.allclose(frame[:, 0], [0.0, 0.0, 1.0])
    assert np.allclose(frame[:, 2], [1.0, 0.0, 0.0])


def test_an_unknown_wing_mode_is_refused_by_the_pose_preview(tmp_path, run_art_tool):
    """``--set wing_mode="flap"`` names no wing mode: refused (65); ``"spread"`` draws."""
    refused = tmp_path / 'refused.png'
    spread = tmp_path / 'spread.png'

    refused_code, refused_printed = run_art_tool(
        triage.main, 'pose', 'tempest', '--set', 'wing_mode="flap"', '--output', str(refused)
    )
    spread_code, spread_printed = run_art_tool(
        triage.main, 'pose', 'tempest', '--set', 'wing_mode="spread"', '--output', str(spread)
    )

    assert refused_code == ExitCode.UNUSABLE_INPUT, refused_printed
    assert not refused.exists()
    assert spread_code == ExitCode.SUCCESS, spread_printed


@pytest.mark.parametrize('direction', ['s', 'e'])
def test_spread_wings_differ_from_folded(direction):
    """``wing_mode='spread'`` draws the wings out."""
    assert owl_rows(direction, Pose(wing_mode='spread')) != owl_rows(direction)


@pytest.mark.parametrize('field', ['body_scale', 'eye_scale', 'model_scale', 'wing_chord'])
@pytest.mark.parametrize('value', [0, -1])
def test_a_scale_or_wing_chord_that_is_not_positive_is_refused(
    field, value, tmp_path, run_art_tool
):
    """Each divides the owl's geometry: zero (a division by zero) or less is refused, exit 65."""
    output = tmp_path / 'pose.png'

    exit_code, printed = run_art_tool(
        triage.main, 'pose', 'tempest', 's', '--set', f'{field}={value}', '--output', str(output)
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert field in printed
    assert 'greater than 0' in printed
    assert not output.exists()
