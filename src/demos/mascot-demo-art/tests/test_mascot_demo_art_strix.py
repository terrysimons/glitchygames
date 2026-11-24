"""Strix's drawing code beyond its shipped frames: what a pose or an emote can ask for.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the shipped
animations never ask for (a glitch over empty rows or pushed off the canvas, no shadow, a head
turned fully sideways, a dark screen, a three-quarter beak, a vein of size 0) and check it shows, or
is the stated no-op.
"""

from __future__ import annotations

import pytest

from mascot_demo_art.canvas_bounds import GROWN_LOOK_HIGH, measure_canvas
from mascot_demo_art.owl_sprite import OwlSpriteError
from mascot_demo_art.owls.strix import emotes_b, owl
from mascot_demo_art.owls.strix.owl import Pose, owl_rows


def blank_canvas() -> owl.Canvas:
    """Return an empty Strix canvas.

    Returns:
        The canvas.

    """
    return owl.Canvas(settings=owl.CANVAS_SETTINGS)


def test_a_glitch_over_empty_rows_changes_nothing():
    """Two empty rows have nothing to tear: no shift and no stray pixel."""
    canvas = blank_canvas()

    canvas.glitch(first_row=10, shift=2)

    assert canvas.rows() == blank_canvas().rows()


def test_a_glitch_over_one_empty_row_tears_only_the_other():
    """A pixel in the first row moves and leaves its stray pixel; the empty second row stays."""
    canvas = blank_canvas()
    canvas.paint(x=10, y=10, glyph='4')

    canvas.glitch(first_row=10, shift=2)

    assert canvas.get(x=12, y=10) == '4'
    assert canvas.get(x=13, y=10) == 'c'
    assert {canvas.get(x=x, y=11) for x in canvas.grid.columns()} == {owl.KEY}


def test_a_glitch_drops_a_pixel_it_would_push_into_the_margin():
    """A pixel shifted within GLITCH_MARGIN of the grown look's side is dropped, not wrapped.

    The side is fixed (``GROWN_LOOK_HIGH``, 48: the owner's grown look), not the canvas's: on a
    canvas grown past it, a pixel pushed to 46 is still dropped and one pushed to 45 kept.
    """
    with measure_canvas(drawing_modules=frozenset(), margin=20):
        canvas = blank_canvas()
    assert canvas.grid.high_x > GROWN_LOOK_HIGH
    canvas.paint(x=42, y=10, glyph='4')
    canvas.paint(x=10, y=10, glyph='4')
    canvas.paint(x=41, y=11, glyph='4')

    canvas.glitch(first_row=10, shift=4)

    assert canvas.get(x=14, y=10) == '4'
    assert canvas.get(x=45, y=11) == '4'
    assert '4' not in {canvas.get(x=x, y=10) for x in range(15, canvas.grid.high_x)}


def test_no_shadow_draws_no_ground_shadow():
    """``shadow=0`` leaves the ground shadow out: the frame differs, and the call paints nothing."""
    canvas = owl.draw_owl('s', finalize=False)
    before = canvas.rows()

    owl.draw_shadow(canvas, center_x=owl.SHADOW_CENTER_X, scale=0.0)

    assert canvas.rows() == before
    assert owl_rows('s', Pose(shadow=0.0)) != owl_rows('s')


def test_a_head_turned_fully_sideways_points_its_tufts_by_their_side_of_the_screen():
    """Facing east with the head turned the rest of the way, the head is exactly side-on."""
    sideways = Pose(head_turn=owl.HEAD_TURN_TOWARD_VIEWER)

    assert owl_rows('e', sideways) != owl_rows('e')


def test_a_dark_screen_and_a_three_quarter_beak_show():
    """``''`` leaves a screen dark; a head turned 40 degrees draws the short beak wedge."""
    assert owl_rows('s', Pose(eye_left='', eye_right='')) != owl_rows('s')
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


def test_an_eye_name_the_owl_cannot_draw_is_refused_not_drawn_dark():
    """An eye name the owl has no shape or state for raises, naming it, rather than a dark eye.

    Facing away (``n``), where neither eye shows: the name is refused whether or not it is seen.
    """
    with pytest.raises(OwlSpriteError, match="eye 'nosuch'"):
        owl.owl_rows('n', owl.Pose(eye_left='nosuch'))
