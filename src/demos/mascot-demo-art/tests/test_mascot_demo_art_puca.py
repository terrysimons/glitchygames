"""Púca's drawing code beyond its shipped frames: what a pose or an emote can ask for.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the shipped
animations never ask for (no shadow, a three-quarter beak, a vein of size 0, a one-pixel socket) and
check it shows, or is the stated no-op.
"""

from __future__ import annotations

import typing

import pytest
from pydantic import ValidationError

from mascot_demo_art.owls.puca import emotes_b, owl
from mascot_demo_art.owls.puca.owl import Pose, owl_rows


def test_the_eye_names_a_pose_takes_are_the_plain_eyes_and_the_eye_shapes():
    """EyeName lists exactly PLAIN_EYES and EYE_GLYPHS, and refuses any other name."""
    assert set(typing.get_args(owl.EyeName.__value__)) == owl.PLAIN_EYES | set(owl.EYE_GLYPHS)
    with pytest.raises(ValidationError):
        Pose.model_validate({'eye_left': 'wink'})


def test_no_shadow_draws_no_ground_shadow():
    """``shadow=0`` leaves the ground shadow out: the frame differs, and the call paints nothing."""
    canvas = owl.draw_owl('s', finalize=False)
    before = canvas.rows()

    owl.draw_shadow(canvas, center_x=owl.SHADOW_CENTER_X, scale=0.0)

    assert canvas.rows() == before
    assert owl_rows('s', Pose(shadow=0.0)) != owl_rows('s')


def test_a_three_quarter_head_draws_the_short_beak_wedge():
    """A head turned 40 degrees puts the beak between facing and profile: a short wedge."""
    assert owl_rows('s', Pose(head_turn=40.0)) != owl_rows('s', Pose(head_turn=60.0))


def test_an_anger_vein_of_size_zero_draws_nothing_and_size_one_draws_one():
    """Size 0 is no vein; size 1 stamps the small one."""
    canvas = owl.draw_owl('s', finalize=False)
    before = canvas.rows()

    emotes_b.anger_vein(canvas, x=2, y=2, size=0)
    unchanged = canvas.rows()
    emotes_b.anger_vein(canvas, x=2, y=2, size=1)

    assert unchanged == before
    assert canvas.rows() != before


def test_a_socket_one_pixel_wide_is_cut_by_its_middle():
    """A one-column socket has no inner side: it is cut as if its middle, and stays open."""
    canvas = owl.draw_owl('s', finalize=False)
    socket = {(10, 10), (10, 11), (10, 12)}
    eye = owl.EyeSocket(
        cells=socket,
        center_screen=(10.0, 11.0, 1.0),
        inner_is_right=True,
        brow=0.0,
        lid=0.0,
        look=0.0,
    )

    open_cells = owl._cut_socket(canvas, eye=eye)

    assert open_cells
    assert open_cells <= socket
