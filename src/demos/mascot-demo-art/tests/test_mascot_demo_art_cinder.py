"""Cinder's drawing options that no shipped frame uses, each drawn and shown to change the owl.

The shipped frames are rebuilt byte for byte in test_mascot_demo_art.py; these draw what an emote
or a pose could ask for that none does yet, so the code that draws it stays tested.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.drawing.canvas import Canvas
from mascot_demo_art.owl_sprite import OwlSpriteError
from mascot_demo_art.owls.cinder import emotes_b, owl


def blank_canvas() -> Canvas:
    """Return an empty canvas with Cinder's glyphs.

    Returns:
        The canvas.

    """
    return Canvas(settings=owl.CANVAS_SETTINGS)


def test_a_shadow_too_small_to_see_is_not_drawn():
    """A shadow at or below the halo threshold paints nothing; a full one paints."""
    small = blank_canvas()
    full = blank_canvas()

    owl.draw_shadow(small, center_x=16.0, scale=0.0)
    owl.draw_shadow(full, center_x=16.0, scale=1.0)

    assert small.rows() == blank_canvas().rows()
    assert full.rows() != blank_canvas().rows()


def test_a_beak_turned_partway_draws_a_short_wedge():
    """Turned 40 degrees the beak is a wedge without its far tip; at 60 it has the tip."""
    assert owl.owl_rows('s', owl.Pose(head_turn=40.0)) != owl.owl_rows(
        's', owl.Pose(head_turn=60.0)
    )


def test_an_anger_vein_of_size_zero_draws_nothing():
    """Size 0 is no vein; size 1 the small one."""
    nothing = blank_canvas()
    small = blank_canvas()

    emotes_b.anger_vein(nothing, x=2, y=2, size=0)
    emotes_b.anger_vein(small, x=2, y=2, size=1)

    assert nothing.rows() == blank_canvas().rows()
    assert small.rows() != blank_canvas().rows()


def test_an_unknown_wing_mode_is_refused():
    """Wings are folded, spread or none: another name is refused, never drawn as one of them."""
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'wings': 'tucked'})


def test_dark_socket_eyes_draw_no_shape():
    """An empty eye name is a dark socket: the frame differs from the default eyes."""
    assert owl.owl_rows('s', owl.Pose(eye_left='', eye_right='')) != owl.owl_rows('s')


def test_no_embers_draws_no_sparks():
    """``embers=0`` draws no drifting sparks: the frame differs from the default's."""
    assert owl.owl_rows('s', owl.Pose(embers=0.0)) != owl.owl_rows('s')


def test_an_eye_name_the_owl_cannot_draw_is_refused_not_drawn_dark():
    """An eye name the owl has no shape or state for raises, naming it, rather than a dark eye.

    Facing away (``n``), where neither eye shows: the name is refused whether or not it is seen.
    """
    with pytest.raises(OwlSpriteError, match="eye 'nosuch'"):
        owl.owl_rows('n', owl.Pose(eye_left='nosuch'))
