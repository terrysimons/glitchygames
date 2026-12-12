"""Patch's drawing: what its poses can ask for beyond its emotes' frames.

Each test draws a pose in this process and checks the asked-for detail shows (the frame differs
from the default pose's) or the stated no-op draws nothing. An unknown style is refused.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.patch.emotes_b import anger_vein
from mascot_demo_art.owls.patch.owl import Pose, draw_owl, owl_rows


def test_no_shadow_draws_none_and_only_the_shadow_rows_change():
    """``shadow=0`` drops the ground shadow: only the bottom rows, where it lies, change."""
    default = owl_rows('s', Pose())
    shadowless = owl_rows('s', Pose(shadow=0.0))

    assert shadowless != default
    assert shadowless[:28] == default[:28]


def test_a_dark_eye_draws_no_shape_in_its_socket():
    """``''`` leaves both sockets dark: no eye shape, unlike the default eyes."""
    assert owl_rows('s', Pose(eye_left='', eye_right='')) != owl_rows('s', Pose())


def test_an_unknown_eye_style_is_refused():
    """A style Patch has no shape for is refused when the pose is made."""
    with pytest.raises(pydantic.ValidationError, match='eye_left'):
        Pose.model_validate({'eye_left': 'squint'})


def test_a_three_quarter_head_draws_the_short_beak_wedge():
    """Turned 40 degrees (three-quarter) the beak is a wedge without the profile's long tip."""
    turned = owl_rows('s', Pose(head_turn=-40.0))
    profile = owl_rows('s', Pose(head_turn=-90.0))

    assert turned != owl_rows('s', Pose())
    assert turned != profile


def test_an_anger_vein_of_size_zero_draws_nothing_and_size_one_draws():
    """Size 0 is no vein (a pulse's rest); size 1 stamps the small one."""
    canvas = draw_owl('s', Pose(), finalize=False)
    before = canvas.rows()

    anger_vein(canvas, x=24, y=2, size=0)
    after_none = canvas.rows()
    anger_vein(canvas, x=24, y=2, size=1)

    assert after_none == before
    assert canvas.rows() != before
