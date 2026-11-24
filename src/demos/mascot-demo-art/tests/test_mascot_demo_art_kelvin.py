"""Kelvin's drawing: what its poses can ask for beyond its emotes' frames.

Each test draws a pose in this process (``owl_rows``) and checks the asked-for detail shows: the
frame differs from the default pose's. An unknown style is refused.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.kelvin.owl import Pose, owl_rows


def test_no_shadow_draws_none_and_only_the_shadow_rows_change():
    """``shadow=0`` drops the ground shadow: only the bottom rows, where it lies, change."""
    default = owl_rows('s', Pose())
    shadowless = owl_rows('s', Pose(shadow=0.0))

    assert shadowless != default
    assert shadowless[:28] == default[:28]


@pytest.mark.parametrize(('field', 'value'), [('eye_left', 'squint'), ('brow', 'furrowed')])
def test_an_unknown_eye_or_brow_style_is_refused(field, value):
    """A style Kelvin has no drawing for is refused when the pose is made."""
    with pytest.raises(pydantic.ValidationError, match=field):
        Pose.model_validate({field: value})
