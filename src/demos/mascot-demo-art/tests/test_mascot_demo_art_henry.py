"""Henry's drawing options no emote of the demo uses, drawn in this process.

The build covers what Henry's sprite file draws; these draw what its drawing code also offers a
pose or a future emote: no monocle, the monocle seen edge-on, the dot eyes, an open profile beak,
no shadow, and an arc of current with a coil tip missing.
"""

from __future__ import annotations

import typing

import pydantic
import pytest

from mascot_demo_art.owls.henry import emotes_b, owl

HEAD_CENTER = (16.0, 11.0)


def blank_canvas() -> owl.Canvas:
    """Return an empty Henry canvas.

    Returns:
        The canvas.

    """
    return owl.Canvas(settings=owl.CANVAS_SETTINGS)


def painted_rows(canvas: owl.Canvas) -> list[int]:
    """Return the rows of a canvas holding a pixel other than the key.

    Returns:
        The rows, top to bottom.

    """
    return [y for y, row in enumerate(canvas.rows()) if any(glyph != owl.KEY for glyph in row)]


def monocle_rows(pose: owl.Pose) -> list[int]:
    """Return the rows the monocle alone paints, facing the viewer.

    Returns:
        The rows.

    """
    canvas = blank_canvas()
    owl.draw_monocle(canvas, direction='s', yaw=owl.YAW['s'], pose=pose, center=HEAD_CENTER)
    return painted_rows(canvas)


def test_without_its_monocle_henry_draws_none():
    """``monocle=False`` paints no ring, glint or chain; the frame differs from the default."""
    assert monocle_rows(owl.Pose(monocle=False)) == []
    assert owl.owl_rows('s', owl.Pose(monocle=False)) != owl.owl_rows('s')


def test_the_monocles_chain_shows_only_while_the_monocle_faces_the_viewer():
    """Facing: the ring and its chain's three links below; turned 40 degrees, the ring alone."""
    facing = monocle_rows(owl.Pose())
    edge_on = monocle_rows(owl.Pose(head_turn=40.0))

    chain_rows = [row for row in facing if row > max(edge_on)]
    assert len(chain_rows) == owl.MONOCLE_CHAIN_LINKS // 2
    assert edge_on


def test_the_glint_on_a_ring_with_no_pixels_draws_nothing():
    """A ring too squeezed to hold a pixel gets no glint (the guard before ``min``)."""
    canvas = blank_canvas()

    owl._draw_glint(canvas, ring_cells=[], glint=-1.0)

    assert painted_rows(canvas) == []


def test_each_eye_style_draws_its_own_eyes_and_an_unknown_one_is_refused():
    """The dot eyes differ from the open ones; a style Henry lacks is refused by the pose."""
    styles = typing.get_args(owl.EyeStyle.__value__)
    drawn = {
        style: tuple(owl.owl_rows('s', owl.Pose(eye_left=style, eye_right=style)))
        for style in styles
    }

    assert len(set(drawn.values())) == len(styles)
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'eye_left': 'spiral'})


def test_an_open_beak_in_profile_shows_its_lower_half():
    """Turned to profile, ``beak_open`` adds the lower beak's tip below the wedge."""
    closed = owl.owl_rows('se', owl.Pose(head_turn=20.0))
    open_beak = owl.owl_rows('se', owl.Pose(head_turn=20.0, beak_open=1))

    assert closed != open_beak


def test_a_shadow_too_small_to_see_is_not_drawn():
    """At scale 0 the shadow paints nothing; at full scale it paints the ground."""
    nothing = blank_canvas()
    full = blank_canvas()

    owl.draw_shadow(nothing, center_x=owl.SHADOW_CENTER_X, scale=0.0)
    owl.draw_shadow(full, center_x=owl.SHADOW_CENTER_X, scale=1.0)

    assert painted_rows(nothing) == []
    assert painted_rows(full)


def test_the_current_jumps_only_between_two_coil_tips():
    """With one coil tip recorded (the other hidden), no arc of current is drawn."""
    one_tip = blank_canvas()
    one_tip.tips.append((10, 6, -1))
    two_tips = blank_canvas()
    two_tips.tips.extend([(10, 6, -1), (22, 6, 1)])

    emotes_b.draw_current(one_tip, frame_index=0)
    emotes_b.draw_current(two_tips, frame_index=0)

    assert painted_rows(one_tip) == []
    assert painted_rows(two_tips)
