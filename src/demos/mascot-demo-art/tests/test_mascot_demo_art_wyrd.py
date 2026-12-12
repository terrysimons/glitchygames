"""Wyrd's drawing code beyond its shipped frames: what a pose or an emote can ask for.

Every shipped frame is checked byte for byte by test_mascot_demo_art.py; these draw what the shipped
animations never ask for (no shadow, a dark eye, a three-quarter beak, a vein of size 0, no threads,
an asymmetric eye squeezed) and check it shows, or is the stated no-op.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mascot_demo_art.canvas_bounds import measure_canvas
from mascot_demo_art.owl_sprite import OwlSpriteError
from mascot_demo_art.owls.wyrd import emotes_b, owl
from mascot_demo_art.owls.wyrd.owl import Pose, owl_rows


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
    """A head turned 45 degrees puts the beak between facing and profile: a short wedge."""
    assert owl_rows('s', Pose(head_turn=45.0)) != owl_rows('s', Pose(head_turn=60.0))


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


def test_no_threads_draws_no_gold_threads():
    """``thread=0`` leaves the wingtip threads out."""
    assert owl_rows('s', Pose(thread=0.0)) != owl_rows('s')


@pytest.mark.parametrize(
    ('side', 'depth', 'kept'), [(1, 1.0, 'ab'), (1, -1.0, 'bc'), (-1, 1.0, 'bc')]
)
def test_an_asymmetric_eye_squeezed_keeps_its_outer_side(side, depth, kept):
    """An eye whose corners differ keeps the columns on its outer side when narrowed to two."""
    rows = ['abc', 'abc', 'abc']

    squashed = owl._squashed_eye(rows=rows, width=2, side=side, depth=depth)

    assert squashed == [kept] * 3


def test_a_symmetric_eye_squeezed_keeps_its_corners():
    """An eye whose corners match keeps both corners when narrowed to two columns."""
    assert owl._squashed_eye(rows=['aba'] * 3, width=2, side=1, depth=1.0) == ['aa'] * 3


def test_an_eye_name_the_owl_cannot_draw_is_refused_not_drawn_dark():
    """An eye name the owl has no shape or state for raises, naming it, rather than a dark eye.

    Facing away (``n``), where neither eye shows: the name is refused whether or not it is seen.
    """
    with pytest.raises(OwlSpriteError, match="eye 'nosuch'"):
        owl.owl_rows('n', owl.Pose(eye_left='nosuch'))


def test_a_thread_stops_at_the_grown_look_whatever_the_canvas():
    """A thread long enough to leave any frame is cut at THREAD_RIGHT, not at the canvas's side.

    The limits are fixed (the owner's grown look, 2026-11-24: x -15 to 46, y -16 to 45), so on a
    canvas grown far past them a long thread still stops at x 46.
    """
    assert (owl.THREAD_LEFT, owl.THREAD_RIGHT, owl.THREAD_TOP, owl.THREAD_BOTTOM) == (
        -15,
        46,
        -16,
        45,
    )
    with measure_canvas(drawing_modules=frozenset(), margin=40):
        canvas = owl.Canvas(settings=owl.CANVAS_SETTINGS)
    canvas.threads.append((20.0, 16.0, 1.0, 0.0))

    owl.draw_threads(canvas, Pose(thread=8.0))

    drawn = [(x, y) for x, y in canvas.grid.cells() if canvas.get(x=x, y=y) != owl.KEY]
    assert max(x for x, _ in drawn) == owl.THREAD_RIGHT
    assert canvas.grid.high_x > owl.THREAD_RIGHT + 1
