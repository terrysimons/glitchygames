"""Kelvin's drawing: what its poses can ask for beyond its emotes' frames.

Each test draws a pose in this process (``owl_rows``) and checks the asked-for detail shows: the
frame differs from the default pose's. An unknown style is refused.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.canvas_bounds import GROWN_LOOK_HIGH, GROWN_LOOK_LOW, measure_canvas
from mascot_demo_art.owls.kelvin.owl import (
    CANVAS_SETTINGS,
    STAMP_MARGIN,
    STAMPS,
    Canvas,
    Pose,
    owl_rows,
)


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


def test_a_stamp_stays_inside_the_grown_look_whatever_the_canvas():
    """A stamp asked for far outside is kept inside the fixed grown-look bounds, less its margin.

    The clamp reads ``GROWN_LOOK_LOW`` and ``GROWN_LOOK_HIGH`` (the owner's grown look,
    2026-11-24), never the canvas's bounds: on a canvas grown well past them, a heart asked for
    at (100, -100) lands with its top-right at (45, -14), as on any other canvas.
    """
    height, width = len(STAMPS['heart']), len(STAMPS['heart'][0])
    with measure_canvas(drawing_modules=frozenset(), margin=40):
        canvas = Canvas(settings=CANVAS_SETTINGS)
    assert canvas.grid.low_y < GROWN_LOOK_LOW
    assert canvas.grid.high_x > GROWN_LOOK_HIGH

    canvas.stamp(name='heart', x=100, y=-100)

    drawn = [
        (x, y)
        for x, y in canvas.grid.cells()
        if canvas.get(x=x, y=y) != CANVAS_SETTINGS.transparency_key
    ]
    assert max(x for x, _ in drawn) == GROWN_LOOK_HIGH - STAMP_MARGIN - 1 == 45
    assert min(y for _, y in drawn) == GROWN_LOOK_LOW + STAMP_MARGIN == -14
    assert max(x for x, _ in drawn) - min(x for x, _ in drawn) == width - 1
    assert max(y for _, y in drawn) - min(y for _, y in drawn) == height - 1
