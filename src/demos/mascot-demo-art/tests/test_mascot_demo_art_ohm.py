"""Ohm's drawing: what its poses can ask for beyond its emotes' frames.

Each test draws a pose in this process (``draw_ohm``) and checks the asked-for detail shows: the
frame differs from the default pose's. An unknown style is refused.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owls.ohm.parts import FRAME, KEY, EyePlacement, Pose, draw_eye, draw_ohm


def test_no_shadow_draws_none_and_only_the_shadow_rows_change():
    """``shadow=0`` drops the ground shadow: only the bottom rows, where it lies, change."""
    default = draw_ohm(Pose())
    shadowless = draw_ohm(Pose(shadow=0.0))

    assert shadowless != default
    assert shadowless[:28] == default[:28]


@pytest.mark.parametrize('style', ['cross', 'spiral'])
def test_the_cross_and_spiral_eyes_draw_their_own_shapes(style):
    """Neither emote uses them; each draws eyes unlike the default's and unlike the other's."""
    styled = draw_ohm(Pose(eye_style=style))
    other = draw_ohm(Pose(eye_style='spiral' if style == 'cross' else 'cross'))

    assert styled != draw_ohm(Pose())
    assert styled != other


@pytest.mark.parametrize(
    ('direction', 'shows'), [('s', True), ('se', True), ('e', True), ('ne', False), ('n', False)]
)
def test_a_blush_shows_only_on_cheeks_that_face_the_viewer(direction, shows):
    """Blushing turned away (``ne``, ``n``): the cheeks out of view stay as they were."""
    blushing = draw_ohm(Pose(direction=direction, blush=1))

    assert (blushing != draw_ohm(Pose(direction=direction))) is shows


@pytest.mark.parametrize(('field', 'value'), [('eye_style', 'squint'), ('direction', 'up')])
def test_an_unknown_eye_style_or_direction_is_refused(field, value):
    """A style or direction Ohm has no drawing for is refused when the pose is made."""
    with pytest.raises(pydantic.ValidationError, match=field):
        Pose.model_validate({field: value})


def eye_rows(*, side: int) -> list[str]:
    """Draw one angry eye exactly at the face's center, as the eye on ``side``.

    Returns:
        The canvas's rows.

    """
    canvas = GlyphGrid(fill=KEY, frame=FRAME)
    draw_eye(
        canvas,
        pose=Pose(slant=1.0),
        placement=EyePlacement(x=16.0, y=12.0, depth=1.0, side=side),
        face_center_x=16.0,
    )
    return canvas.rows()


def test_an_eye_at_the_faces_center_takes_its_inner_corner_from_its_side():
    """With no side of the face to lean toward, the left and right eyes slant as mirror images."""
    left = eye_rows(side=-1)
    right = eye_rows(side=1)

    assert left != GlyphGrid(fill=KEY, frame=FRAME).rows()
    assert left != right
    # The lid's slant mirrors (the eye's outline and lid glyphs), the glint stays upper left
    lid = 'oTr'
    # Columns 13 to 18 of the figure, in rows that start at the frame's first column
    eye = slice(13 + FRAME.figure_left, 19 + FRAME.figure_left)
    left_lid = [''.join(glyph if glyph in lid else KEY for glyph in row[eye]) for row in left]
    right_lid = [''.join(glyph if glyph in lid else KEY for glyph in row[eye]) for row in right]
    assert left_lid == [row[::-1] for row in right_lid]
