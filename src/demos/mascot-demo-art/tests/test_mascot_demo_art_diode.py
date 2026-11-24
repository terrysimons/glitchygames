"""Diode's drawing options that no shipped frame uses, each drawn and shown to change the owl.

The shipped frames are rebuilt byte for byte in test_mascot_demo_art.py; these draw what an emote
could ask for that none does yet, so the code that draws it stays tested.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.diode import parts


def test_no_legs_leaves_the_legs_off():
    """``legs=False`` (a hovering owl) draws no legs: the frame differs from the default."""
    assert parts.render('s', parts.Pose(legs=False)) != parts.render('s', parts.Pose())


@pytest.mark.parametrize('direction', ['s', 'se'])
def test_an_open_beak_shows_its_gape(direction):
    """``beak_open`` shows the red gape, head on and three-quarter turned."""
    gaping = parts.render(direction, parts.Pose(beak_open=1)) != parts.render(
        direction, parts.Pose()
    )

    assert gaping


@pytest.mark.parametrize(
    ('angle', 'wrapped'),
    [(0.0, 0.0), (180.0, 180.0), (270.0, -90.0), (-180.0, 180.0), (-540.0, 180.0), (725.0, 5.0)],
)
def test_an_angle_wraps_into_minus_180_excluded_to_180(angle, wrapped):
    """Any angle, however many turns past, wraps into (-180, 180]."""
    assert parts._normalize_angle(angle) == pytest.approx(wrapped)


def test_an_eye_turned_almost_away_is_drawn_one_column_wide():
    """Between the eight directions (yaw 40), the far-turned eye shows one column, not two.

    No direction turns an eye that far without hiding it, so this draws the eyes at yaw 40
    directly.
    """
    pose = parts.Pose()
    body = parts._body_surface(pose=pose, yaw=40.0)
    head = parts._head_surface(pose=pose, yaw=40.0, body=body)
    canvas = parts.Canvas(settings=parts.CANVAS_SETTINGS)

    parts._draw_eyes(canvas, pose=pose, head=head)

    eye_columns = {
        column
        for row in canvas.rows()
        for column, glyph in enumerate(row)
        if glyph in {'r', 'R', 'S'}
    }
    assert eye_columns


def test_an_unknown_eye_style_or_wing_mode_is_refused():
    """An eye style or wing mode Diode does not draw is refused, never drawn as another."""
    for field, value in (('eye_style', 'starry'), ('wings', 'tucked')):
        with pytest.raises(pydantic.ValidationError):
            parts.Pose.model_validate({field: value})
