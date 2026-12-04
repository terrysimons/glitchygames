"""Glamour's drawing options no emote of the demo uses, drawn in this process.

The build covers what Glamour's sprite file draws; these draw what its drawing code also offers a
pose or a future emote: no shadow, a dark eye socket, the beak's turns, and its eye names.
"""

from __future__ import annotations

import itertools
import typing

import pydantic
import pytest

from mascot_demo_art.owls.glamour import owl


def blank_canvas() -> owl.Canvas:
    """Return an empty Glamour canvas.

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


def test_an_empty_eye_name_leaves_a_dark_socket():
    """``eye_left=''`` draws no eye shape in that socket."""
    assert owl.owl_rows('s', owl.Pose(eye_left='', eye_right='')) != owl.owl_rows('s')


def test_the_beak_is_two_pixels_head_on_a_short_wedge_turned_and_a_long_one_in_profile():
    """Turning the head: 4 pixels facing, 3 in three-quarter, 4 with the hooked tip, then none."""
    counts = []
    for yaw in range(0, 91, 5):
        canvas = blank_canvas()
        head = owl.Head(yaw=yaw, center=(16.0, 11.0), eye_elevation=0.0)
        owl._paint_beak(canvas, head=head, pose=owl.Pose())
        counts.append(painted(canvas))

    assert [count for count, _ in itertools.groupby(counts)] == [4, 3, 4, 0]


def test_the_eye_names_are_the_shapes_and_the_dark_socket():
    """The names are EYE_GLYPHS' and ''; an unknown name or wing style is refused."""
    assert set(typing.get_args(owl.EyeName.__value__)) == {*owl.EYE_GLYPHS, ''}
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'eye_left': 'blink'})
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'wings': 'tucked'})
