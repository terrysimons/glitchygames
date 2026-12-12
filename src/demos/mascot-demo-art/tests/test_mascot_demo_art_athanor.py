"""Athanor's drawing that no shipped frame shows, each drawn and shown to change the owl.

The shipped frames are rebuilt byte for byte in test_mascot_demo_art.py. The thinking sparks and
the hip-band and ash-door rivets are drawn by code no shipped frame reaches (every spark lands on
the body; no pixel meets a rivet's condition: plans/future-work.md, "Assets and art"), so these
tests call that code where it can show.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.drawing.canvas import Canvas
from mascot_demo_art.owl_sprite import OwlSpriteError
from mascot_demo_art.owls.athanor import emotes_b, owl


def blank_canvas() -> Canvas:
    """Return an empty canvas with Athanor's glyphs.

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


def test_dark_peephole_eyes_draw_no_coal_shape():
    """An empty eye name is a dark peephole: the frame differs from the open coals."""
    assert owl.owl_rows('s', owl.Pose(eye_left='', eye_right='')) != owl.owl_rows('s')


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


def test_the_thinking_sparks_show_where_the_canvas_is_empty():
    """On an empty canvas each frame's two sparks are painted, in their cooling glyphs.

    In the shipped thinking emote every spark lands on the owl's body, so none shows there.
    """
    canvas = blank_canvas()

    emotes_b.draw_sparks(canvas, index=0)

    painted = {glyph for row in canvas.rows() for glyph in row} - {owl.KEY}
    # Index 0: one spark at its first step, the other four steps up
    assert painted == {emotes_b.SPARK_GLYPHS[0], emotes_b.SPARK_GLYPHS[4]}


def band_surface(*, column: int, elevation: float) -> owl.Surface:
    """Return a body pixel at this column from the texture's origin and this elevation.

    Returns:
        The surface pixel.

    """
    return owl.Surface(
        cell=(column, 20),
        normal=(0.0, 0.0, 1.0),
        world=(0.0, 0.0, 1.0),
        azimuth=0.0,
        elevation=elevation,
    )


def body_features(
    *, door_center: tuple[float, float, float] = (16.0, 20.0, 1.0)
) -> owl.BodyFeatures:
    """Return body features with the texture's origin at column 0 and the door facing the viewer.

    Returns:
        The features.

    """
    return owl.BodyFeatures(
        belly_direction=(0.0, 0.0, -1.0),
        door_direction=(0.0, 0.0, 1.0),
        belly_center=(16.0, 20.0, -1.0),
        door_center=door_center,
        wing_centers=(),
        origin=(0, 20),
    )


def test_the_hip_band_draws_a_rivet_on_its_rivet_columns():
    """Inside the hip band's rivet row, the rivet column is a rivet; the next column is iron."""
    features = body_features()
    elevation = sum(owl.HIP_RIVETS) / 2
    rivet = owl._iron_band_glyph(
        glyph='.',
        features=features,
        surface=band_surface(column=owl.HIP_RIVET_COLUMN, elevation=elevation),
    )
    plain = owl._iron_band_glyph(
        glyph='.',
        features=features,
        surface=band_surface(column=owl.HIP_RIVET_COLUMN + 1, elevation=elevation),
    )

    assert rivet == 'Z'
    assert plain != 'Z'


def test_the_ash_door_draws_a_rivet_beside_its_slit():
    """On the door, away from the slit, the rivet column is a rivet; the next column is iron."""
    features = body_features(door_center=(10.0, 40.0, 1.0))
    pose = owl.Pose()
    rivet = owl._ash_door_glyph(
        glyph='.',
        features=features,
        pose=pose,
        surface=band_surface(column=owl.DOOR_RIVET_COLUMN, elevation=0.0),
    )
    plain = owl._ash_door_glyph(
        glyph='.',
        features=features,
        pose=pose,
        surface=band_surface(column=owl.DOOR_RIVET_COLUMN + 1, elevation=0.0),
    )

    assert rivet == 'Z'
    assert plain != 'Z'


def test_an_unknown_wing_mode_is_refused():
    """Wings are folded, spread or none: another name is refused, never drawn as one of them."""
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'wings': 'tucked'})


def test_an_eye_name_the_owl_cannot_draw_is_refused_not_drawn_dark():
    """An eye name the owl has no shape or state for raises, naming it, rather than a dark eye.

    Facing away (``n``), where neither eye shows: the name is refused whether or not it is seen.
    """
    with pytest.raises(OwlSpriteError, match="eye 'nosuch'"):
        owl.owl_rows('n', owl.Pose(eye_left='nosuch'))
