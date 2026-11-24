"""Hertz's drawing options no emote of the demo uses, drawn in this process.

The build covers what Hertz's sprite file draws; these draw what its drawing code also offers a
pose or a future emote: no shadow, no anger vein, a dark screen, and the beak's short wedge.
"""

from __future__ import annotations

import itertools

import pytest

from mascot_demo_art.drawing.geometry import Head
from mascot_demo_art.owl_sprite import OwlSpriteError
from mascot_demo_art.owls.hertz import emotes_b, owl


def blank_canvas() -> owl.Canvas:
    """Return an empty Hertz canvas.

    Returns:
        The canvas.

    """
    return owl.Canvas(settings=owl.CANVAS_SETTINGS)


def painted(canvas: owl.Canvas) -> int:
    """Return how many pixels of a canvas are not the key.

    Returns:
        The count.

    """
    return sum(glyph != owl.KEY for row in canvas.rows() for glyph in row)


def test_a_shadow_too_small_to_see_is_not_drawn():
    """At scale 0 the shadow paints nothing; at full scale it paints the ground."""
    nothing = blank_canvas()
    full = blank_canvas()

    owl.draw_shadow(nothing, center_x=owl.SHADOW_CENTER_X, scale=0.0)
    owl.draw_shadow(full, center_x=owl.SHADOW_CENTER_X, scale=1.0)

    assert painted(nothing) == 0
    assert painted(full) > 0
    assert owl.owl_rows('s', owl.Pose(shadow=0.0)) != owl.owl_rows('s')


def test_an_anger_vein_of_size_zero_draws_nothing():
    """Size 0 is no vein; size 1 a small one and size 2 a big one."""
    sizes = {}
    for size in (0, 1, 2):
        canvas = blank_canvas()
        emotes_b.anger_vein(canvas, x=10, y=4, size=size)
        sizes[size] = painted(canvas)

    assert sizes[0] == 0
    assert 0 < sizes[1] < sizes[2]


def test_an_empty_eye_name_leaves_a_dark_screen():
    """``eye_left=''`` draws neither a waveform nor a shape on that screen."""
    dark = owl.owl_rows('s', owl.Pose(eye_left='', eye_right=''))

    assert dark != owl.owl_rows('s')
    assert dark != owl.owl_rows('s', owl.Pose(eye_left='flat', eye_right='flat'))


def test_the_beak_is_two_pixels_head_on_a_short_wedge_turned_and_a_long_one_in_profile():
    """Turning the head: 4 pixels facing, 3 in three-quarter, 4 with the hooked tip, then none."""
    counts = []
    for yaw in range(0, 91, 5):
        canvas = blank_canvas()
        owl._draw_beak(canvas, head=Head(yaw=yaw, center=(16.0, 11.0)), pose=owl.Pose())
        counts.append(painted(canvas))

    assert [count for count, _ in itertools.groupby(counts)] == [4, 3, 4, 0]


def test_an_eye_name_the_owl_cannot_draw_is_refused_not_drawn_dark():
    """An eye name the owl has no shape or state for raises, naming it, rather than a dark eye.

    Facing away (``n``), where neither eye shows: the name is refused whether or not it is seen.
    """
    with pytest.raises(OwlSpriteError, match="eye 'nosuch'"):
        owl.owl_rows('n', owl.Pose(eye_left='nosuch'))
