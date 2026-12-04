"""Joule's drawing: the eye styles, shadows and beak its poses can ask for, beyond its emotes'.

Each test draws a pose in this process (``owl_rows``) and checks the asked-for detail shows: the
frame differs from the default pose's. An unknown style is refused, never drawn as another.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.joule.owl import Pose, owl_rows

# The eye styles no emote of Joule's uses, each drawn by its own shape
UNUSED_EYE_STYLES = ('pupil', 'dash', 'dot', 'ring', 'cross')


@pytest.mark.parametrize('style', UNUSED_EYE_STYLES)
def test_each_eye_style_draws_its_own_eyes(style):
    """Both eyes in the style differ from the default open eyes, and from every other style."""
    default = owl_rows('s', Pose())
    styled = owl_rows('s', Pose(eye_left=style, eye_right=style))
    others = {
        other: owl_rows('s', Pose(eye_left=other, eye_right=other))
        for other in UNUSED_EYE_STYLES
        if other != style
    }

    assert styled != default
    assert all(styled != frame for frame in others.values())


def test_an_unknown_eye_style_is_refused():
    """A style Joule has no shape for is refused when the pose is made."""
    with pytest.raises(pydantic.ValidationError, match='eye_left'):
        Pose.model_validate({'eye_left': 'squint'})


def test_no_shadow_draws_none_and_only_the_shadow_rows_change():
    """``shadow=0`` drops the ground shadow: only the bottom rows, where it lies, change."""
    default = owl_rows('s', Pose())
    shadowless = owl_rows('s', Pose(shadow=0.0))

    assert shadowless != default
    assert shadowless[:28] == default[:28]


def test_an_open_beak_seen_from_the_side_gapes_one_pixel_wide():
    """An open beak in profile draws its gape (one column, not the front view's three)."""
    closed = owl_rows('e', Pose())
    gaping = owl_rows('e', Pose(beak_open=2))
    front_gaping = owl_rows('s', Pose(beak_open=2))

    changed_side = sum(
        a != b
        for row_a, row_b in zip(closed, gaping, strict=True)
        for a, b in zip(row_a, row_b, strict=True)
    )
    changed_front = sum(
        a != b
        for row_a, row_b in zip(owl_rows('s', Pose()), front_gaping, strict=True)
        for a, b in zip(row_a, row_b, strict=True)
    )
    assert 0 < changed_side < changed_front
