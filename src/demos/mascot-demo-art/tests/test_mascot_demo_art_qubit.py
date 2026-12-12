"""Qubit's drawing code: what a pose field can ask for beyond the shipped frames.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the
shipped animations never ask for (no shadow, no ghost, no orbit, the dizzy eyes, a blush or an
open beak seen from the side, an eye on the face's middle) and check it shows.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mascot_demo_art.owls.qubit import parts
from mascot_demo_art.owls.qubit.parts import Pose, draw_qubit


@pytest.mark.parametrize(
    'changed',
    [
        pytest.param({'shadow': 0.0}, id='no-shadow'),
        pytest.param({'ghost': False}, id='no-ghost'),
        pytest.param({'orbit': None}, id='no-orbit'),
        pytest.param({'eye_style': 'dizzy'}, id='dizzy-eyes'),
    ],
)
def test_a_pose_field_the_shipped_frames_never_set_changes_the_drawing(changed):
    """Leaving out the shadow, the ghost or the orbit, or dizzy eyes, each shows in the frame."""
    assert draw_qubit(Pose(**changed)) != draw_qubit(Pose())


@pytest.mark.parametrize(
    'changed',
    [
        pytest.param({'blush': 1}, id='blush'),
        pytest.param({'beak_open': 1}, id='open-beak'),
    ],
)
def test_a_blush_and_an_open_beak_show_from_the_side(changed):
    """Facing east, a blush shows on the near cheek only, and the hooked beak opens."""
    assert draw_qubit(Pose(direction='e', **changed)) != draw_qubit(Pose(direction='e'))


def test_an_eye_on_the_faces_middle_takes_its_inner_side_from_its_own_side():
    """An eye straight in front of the face's center slants its lid away from its own side."""
    canvas = parts.new_canvas()
    left = parts.new_canvas()
    eye = parts.EyeSpot(x=16.0, y=14.0, depth=1.0, side=-1)
    other = parts.EyeSpot(x=16.0, y=14.0, depth=1.0, side=1)
    angry = Pose(slant=1.0)

    parts.draw_eye(canvas, angry, eye, face_center_x=16.0)
    parts.draw_eye(left, angry, other, face_center_x=16.0)

    assert canvas.rows() != left.rows()


def test_an_unknown_eye_style_or_wing_mode_is_refused():
    """The eye styles and wing modes are fixed lists: another value is refused."""
    with pytest.raises(ValidationError):
        Pose.model_validate({'eye_style': 'squint'})
    with pytest.raises(ValidationError):
        Pose.model_validate({'wings': 'none'})


def test_a_glance_past_the_iris_drops_the_highlight_off_the_eye():
    """Looking two pixels left and up moves the highlight's pixel off the iris: it is not drawn."""
    glancing = draw_qubit(Pose(look_offset_x=-2, look_offset_y=-2))

    assert glancing != draw_qubit(Pose())
    assert glancing != draw_qubit(Pose(look_offset_x=-1, look_offset_y=-1))
