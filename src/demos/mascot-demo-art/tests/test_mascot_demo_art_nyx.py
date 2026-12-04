"""Nyx's drawing: what its poses can ask for beyond its emotes' frames.

Each test draws a pose in this process (``owl_rows``) and checks the asked-for detail shows: the
frame differs from the default pose's. An unknown style is refused.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS, Canvas
from mascot_demo_art.drawing.geometry import direction_vector
from mascot_demo_art.owls.nyx.owl import (
    CANVAS_SETTINGS,
    FEATHER,
    Placement,
    Pose,
    draw_stars,
    owl_rows,
)


def test_no_shadow_draws_none_and_only_the_shadow_rows_change():
    """``shadow=0`` drops the ground shadow: only the bottom rows, where it lies, change."""
    default = owl_rows('s', Pose())
    shadowless = owl_rows('s', Pose(shadow=0.0))

    assert shadowless != default
    assert shadowless[:28] == default[:28]


def test_an_open_beak_gapes_below_it():
    """``beak_open`` draws the gape under the beak, facing the viewer or turned."""
    for direction in ('s', 'se'):
        assert owl_rows(direction, Pose(beak_open=2)) != owl_rows(direction, Pose()), direction


def test_a_three_quarter_head_draws_the_short_beak_wedge():
    """Turned 40 degrees (three-quarter) the beak is a wedge without the profile's long tip."""
    turned = owl_rows('s', Pose(head_turn=-40.0))

    assert turned != owl_rows('s', Pose())
    assert turned != owl_rows('s', Pose(head_turn=-90.0))


def test_a_dark_eye_draws_nothing_in_its_socket():
    """``''`` leaves both sockets dark, unlike the default eyes."""
    assert owl_rows('s', Pose(eye_left='', eye_right='')) != owl_rows('s', Pose())


def test_an_unknown_eye_style_is_refused():
    """A style Nyx has no shape for is refused when the pose is made."""
    with pytest.raises(pydantic.ValidationError, match='eye_left'):
        Pose.model_validate({'eye_left': 'squint'})


def plus_star_canvas(*, around: str) -> tuple[Canvas, tuple[int, int]]:
    """Draw one plus-shaped star on a feather pixel whose four neighbors are ``around``.

    The star faces the viewer straight on (azimuth and elevation 0, so depth 1, index 0, phase
    0: a bright ``y`` with the plus around it).

    Returns:
        The canvas and the star's pixel.

    """
    placement = Placement(yaw=0.0, center_x=16.0, center_y=16.0, radius_x=8.0, radius_y=8.0)
    screen_x, screen_y, _depth = placement.project(
        direction_vector(azimuth_degrees=0.0, elevation_degrees=0.0)
    )
    cell = (round(screen_x - 0.5), round(screen_y - 0.5))
    canvas = Canvas(settings=CANVAS_SETTINGS)
    canvas.paint(x=cell[0], y=cell[1], glyph=FEATHER[2])
    for step_x, step_y in NEIGHBOR_STEPS:
        canvas.paint(x=cell[0] + step_x, y=cell[1] + step_y, glyph=around)
    draw_stars(canvas, Pose(), ((0, 0),), placement=placement, step=1)
    return canvas, cell


def test_a_plus_star_spreads_onto_the_body_but_never_onto_other_pixels():
    """Its arms light feather neighbors (``Y``) and leave an outline or key neighbor as it is."""
    on_feathers, cell = plus_star_canvas(around=FEATHER[2])
    on_outline, _cell = plus_star_canvas(around='o')

    neighbors = [(cell[0] + step_x, cell[1] + step_y) for step_x, step_y in NEIGHBOR_STEPS]
    assert on_feathers.get(x=cell[0], y=cell[1]) == 'y'
    assert {on_feathers.get(x=x, y=y) for x, y in neighbors} == {'Y'}
    assert on_outline.get(x=cell[0], y=cell[1]) == 'y'
    assert {on_outline.get(x=x, y=y) for x, y in neighbors} == {'o'}
