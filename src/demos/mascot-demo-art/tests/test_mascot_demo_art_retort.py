"""Retort's drawing code: what its pose preview (``triage pose retort --set``) can ask for.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the
shipped animations never ask for (spiral eyes, a wing raised on its own, no shadow, a bulb
squashed until the glass streak meets the liquid) and check it shows, through the triage tool's
pose and in this process.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.exit_codes import ExitCode
from mascot_demo_art import triage
from mascot_demo_art.owls.retort.parts import Pose, render

if TYPE_CHECKING:
    from pathlib import Path


def posed_png(*, run_art_tool, output: Path, fields: tuple[str, ...]) -> bytes:
    """Draw Retort facing south with these ``--set`` fields and return the PNG's pixels.

    Returns:
        The pixels, as RGB bytes.

    """
    arguments = ['pose', 'retort', 's', '--output', str(output)]
    for field in fields:
        arguments.extend(['--set', field])
    exit_code, printed = run_art_tool(triage.main, *arguments)
    assert exit_code == ExitCode.SUCCESS, printed
    return pygame.image.tobytes(pygame.image.load(str(output)), 'RGB')


@pytest.mark.parametrize(
    'field',
    [
        pytest.param('eye_mode="spiral"', id='spiral-eyes'),
        pytest.param('wing_left_angle=0.3', id='left-wing-raised'),
        pytest.param('shadow=0', id='no-shadow'),
    ],
)
def test_the_pose_preview_draws_a_field_the_shipped_frames_never_set(field, tmp_path, run_art_tool):
    """``triage pose retort --set FIELD`` draws another picture from the default pose."""
    default = posed_png(run_art_tool=run_art_tool, output=tmp_path / 'default.png', fields=())
    changed = posed_png(run_art_tool=run_art_tool, output=tmp_path / 'changed.png', fields=(field,))

    assert changed != default


def test_a_spiral_eye_and_a_lone_raised_wing_draw_in_process():
    """The same fields drawn by Retort's own render: each differs from the default pose."""
    default = render('s', Pose())

    assert render('s', Pose(eye_mode='spiral')) != default
    assert render('s', Pose(wing_left_angle=0.3)) != render('s', Pose(wing_left_angle=None))
    assert render('w', Pose(wing_left_angle=0.3)) != render('w', Pose())
    assert render('s', Pose(shadow=0)) != default


def test_a_squashed_bulb_skips_the_streak_where_the_glass_is_liquid():
    """Squashed by 4 pixels, the streak's rows run into the liquid: the streak paints less."""
    assert render('s', Pose(squash=4)) != render('s', Pose(squash=3))


def test_an_unknown_eye_mode_is_refused_by_the_pose_preview(tmp_path, run_art_tool):
    """``--set eye_mode="wink"`` names no eye mode: refused (65), nothing written."""
    output = tmp_path / 'pose.png'

    exit_code, printed = run_art_tool(
        triage.main, 'pose', 'retort', '--set', 'eye_mode="wink"', '--output', str(output)
    )

    assert exit_code == ExitCode.UNUSABLE_INPUT, printed
    assert 'eye_mode' in printed
    assert not output.exists()
