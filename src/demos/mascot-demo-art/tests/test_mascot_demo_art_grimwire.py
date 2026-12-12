"""Grimwire's drawing options no emote of the demo uses, drawn in this process.

The build covers what Grimwire's sprite file draws; these draw what its drawing code also offers a
pose or a future emote: ``draw_owl``'s spread wings, flap and no shadow, an unetched cover, the
pose's mirror flag, and ``compose`` with no effects.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.grimwire import emotes_b, owl

POSE = owl.Pose(direction='s')
LOOK = owl.Look()


def layers(canvas: owl.Canvas) -> list[list[str]]:
    """Return every layer of a canvas as rows (the key where empty).

    Returns:
        The layers' rows.

    """
    return [layer.rows(empty=owl.KEY) for layer in canvas.layers.values()]


def test_draw_owl_spreads_and_flaps_its_wings_when_asked():
    """Spread wings differ from folded ones, and a flap moves them."""
    folded = owl.draw_owl(POSE, look=LOOK)
    spread = owl.draw_owl(POSE, look=LOOK, wings='spread')
    flapped = owl.draw_owl(POSE, look=LOOK, wings='spread', flap=1.0)

    assert spread != folded
    assert flapped != spread
    with pytest.raises(pydantic.ValidationError):
        owl.Pose.model_validate({'direction': 'up'})


def test_draw_owl_without_a_shadow_draws_none():
    """``shadow=False`` leaves the ground under the owl empty."""
    assert owl.draw_owl(POSE, look=LOOK, shadow=False) != owl.draw_owl(POSE, look=LOOK)


@pytest.mark.parametrize(
    ('panel', 'etched'),
    [
        # A cover wide and tall enough carries its circuit trace, unless asked not to
        (owl.Panel(left=4, top=4, right=12, bottom=12), True),
        # Narrower than COVER_ETCHED_MINIMUM_SPAN: never etched
        (owl.Panel(left=4, top=4, right=4 + owl.COVER_ETCHED_MINIMUM_SPAN - 1, bottom=12), False),
    ],
)
def test_a_cover_is_etched_only_when_asked_and_big_enough(panel, etched):
    """``etch=False`` (or a small cover) leaves the leather without the trace."""
    with_etch = owl.new_canvas('s')
    without_etch = owl.new_canvas('s')

    owl.draw_cover_panel(with_etch, panel)
    owl.draw_cover_panel(without_etch, panel, etch=False)

    assert (layers(with_etch) != layers(without_etch)) == etched


def test_the_pose_mirrors_the_west_facing_directions():
    """West-facing directions draw the canonical view flipped; the others do not."""
    mirrored = {
        direction
        for direction in owl.DIRECTION_VIEWS
        if owl.Pose.model_validate({'direction': direction}).mirror
    }

    assert mirrored == {
        direction for direction, (_view, flip) in owl.DIRECTION_VIEWS.items() if flip
    }
    assert mirrored
    assert not owl.Pose(direction='s').mirror


def test_compose_without_effects_draws_the_owl_alone():
    """No effects callback: the owl as compose draws it, with nothing over it."""
    plain = emotes_b.compose(POSE, LOOK)
    with_effects = emotes_b.compose(
        POSE, LOOK, effects=lambda canvas: canvas.put(x=2, y=2, glyph='U', layer='effects')
    )

    assert plain != with_effects
    assert plain == emotes_b.compose(POSE, LOOK, effects=lambda _canvas: None)
