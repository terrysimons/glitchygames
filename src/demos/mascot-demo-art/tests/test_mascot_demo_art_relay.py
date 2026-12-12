"""Relay's drawing code beyond its shipped frames: what a pose or an emote can ask for.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the shipped
animations never ask for (no shadow, a dark eye, a three-quarter beak, a vein of size 0) and check
it shows, or is the stated no-op.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mascot_demo_art.owl_sprite import OwlSpriteError
from mascot_demo_art.owls.relay import emotes_b
from mascot_demo_art.owls.relay import parts as owl
from mascot_demo_art.owls.relay.parts import Pose, owl_rows


def test_no_shadow_draws_no_ground_shadow():
    """``shadow=0`` leaves the ground shadow out: the frame differs, and the call paints nothing."""
    canvas = owl.draw_owl('s', finalize=False)
    before = canvas.rows()

    owl.draw_shadow(canvas, center_x=owl.SHADOW_CENTER_X, scale=0.0)

    assert canvas.rows() == before
    assert owl_rows('s', Pose(shadow=0.0)) != owl_rows('s')


def test_an_eye_naming_no_shape_is_left_dark():
    """``''`` (or any name the eye shapes lack) leaves the eye dark, behind its lid."""
    assert owl_rows('s', Pose(eye_left='', eye_right='')) != owl_rows('s')


def test_a_three_quarter_head_draws_the_short_beak_wedge():
    """A head turned 40 degrees puts the beak between facing and profile: a short wedge."""
    assert owl_rows('s', Pose(head_turn=40.0)) != owl_rows('s', Pose(head_turn=60.0))


def test_an_anger_vein_of_size_zero_draws_nothing():
    """Size 0 is no vein; size 1 stamps the small one."""
    canvas = owl.draw_owl('s', finalize=False)
    before = canvas.rows()

    emotes_b.anger_vein(canvas, x=2, y=2, size=0)
    unchanged = canvas.rows()
    emotes_b.anger_vein(canvas, x=2, y=2, size=1)

    assert unchanged == before
    assert canvas.rows() != before


def test_an_unknown_wing_mode_is_refused():
    """The wings are folded, spread or none: another value is refused."""
    with pytest.raises(ValidationError):
        Pose.model_validate({'wings': 'flapping'})


def test_an_eye_name_the_owl_cannot_draw_is_refused_not_drawn_dark():
    """An eye name the owl has no shape or state for raises, naming it, rather than a dark eye.

    Facing away (``n``), where neither eye shows: the name is refused whether or not it is seen.
    """
    with pytest.raises(OwlSpriteError, match="eye 'nosuch'"):
        owl.owl_rows('n', owl.Pose(eye_left='nosuch'))
