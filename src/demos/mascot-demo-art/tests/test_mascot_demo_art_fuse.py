"""Fuse's drawing options no emote of the demo uses, drawn in this process.

The build covers what Fuse's sprite file draws; these draw what its drawing code also offers a
pose or a future emote: no shadow, short ear tufts, the beak's turns, and its eye names.
"""

from __future__ import annotations

import itertools
import typing

import pydantic
import pytest

from mascot_demo_art.drawing.geometry import Head
from mascot_demo_art.owls.fuse import owl


def blank_canvas() -> owl.Canvas:
    """Return an empty Fuse canvas.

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


def test_a_tuft_lowered_below_its_full_height_loses_its_inner_pixel():
    """Lowered to under TUFT_FULL_HEIGHT, a tuft is drawn without the pixel beside its tip."""
    short = owl.owl_rows('s', owl.Pose(tuft_lift=owl.TUFT_FULL_HEIGHT - owl.TUFT_HEIGHT - 1))
    full = owl.owl_rows('s', owl.Pose(tuft_lift=owl.TUFT_FULL_HEIGHT - owl.TUFT_HEIGHT))

    assert short != full


def test_the_beak_turns_from_a_hooked_wedge_to_a_long_one_in_profile():
    """Turning the head: 2 pixels facing, 3 in three-quarter, 4 with the hooked tip, then none."""
    counts = []
    for yaw in range(0, 91, 5):
        canvas = blank_canvas()
        owl._draw_beak(canvas, head=Head(yaw=yaw, center=(16.0, 11.0)), pose=owl.Pose())
        counts.append(painted(canvas))

    assert [count for count, _ in itertools.groupby(counts)] == [2, 3, 4, 0]


def test_the_eye_names_are_the_pupils_and_the_hot_glare():
    """Every pupil draws, glare_hot too; an unknown name is refused, not drawn as nothing."""
    names = set(typing.get_args(owl.EyeName.__value__))

    assert names == {*owl.PUPILS, 'glare_hot'}
    assert owl.owl_rows('s', owl.Pose(eye_left='glare_hot', eye_right='glare_hot')) != (
        owl.owl_rows('s', owl.Pose(eye_left='glare', eye_right='glare'))
    )
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'eye_left': 'blink'})
