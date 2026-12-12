"""Augur's drawing options that no shipped frame uses, each drawn and shown to change the owl.

The shipped frames are rebuilt byte for byte in test_mascot_demo_art.py; these draw what an emote
could ask for that none does yet, so the code that draws it stays tested.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.augur import owl


def frame(**fields: object) -> list[str]:
    """Return Augur's frame for a pose with these fields.

    Returns:
        The rows.

    """
    return owl.render(owl.Pose.model_validate(fields))


@pytest.mark.parametrize('yaw', [0.0, 180.0])
def test_auto_wings_show_red_from_behind_and_cream_from_the_front(yaw):
    """``auto`` cards are cream facing the viewer and red from behind: the front differs from red.

    From behind, auto draws the red cards the default draws.
    """
    auto = frame(yaw=yaw, wing_mode='auto', wing_left=40.0, wing_right=40.0)
    red = frame(yaw=yaw, wing_left=40.0, wing_right=40.0)
    cream = frame(yaw=yaw, wing_mode='cream', wing_left=40.0, wing_right=40.0)

    assert auto == (red if yaw else cream)


def test_no_chest_glow_leaves_the_emblem_off():
    """``chest_glow=False`` draws the panel without its emblem."""
    assert frame(chest_glow=False) != frame()


@pytest.mark.parametrize(('yaw', 'emblem_shows'), [(55.0, True), (70.0, False)])
def test_a_turned_chest_draws_only_the_emblem_that_fits(yaw, emblem_shows):
    """Turned, the panel narrows: at 55 degrees the emblem's inner pixels still show, at 70 none.

    So the frame differs from the same turn without the glow only while some of it fits.
    """
    differs = frame(yaw=yaw) != frame(yaw=yaw, chest_glow=False)

    assert differs is emblem_shows


def test_an_open_beak_in_profile_shows_its_gape():
    """In profile, ``beak_open`` adds the dark gape below the hook."""
    assert frame(yaw=90.0, beak_open=1) != frame(yaw=90.0)


def test_cheeks_show_only_under_an_eye_facing_the_viewer():
    """Three-quarter turned, the far eye's cheek is left off: fewer blush pixels than facing."""
    facing = frame(cheeks=True)
    turned = frame(cheeks=True, yaw=60.0)

    def blush(rows: list[str]) -> int:
        return sum(row.count('L') for row in rows)

    assert 0 < blush(turned) < blush(facing)


def test_an_unknown_style_is_refused():
    """A wing mode, eye style or brow the owl does not draw is refused, never drawn as another."""
    for field, value in (('wing_mode', 'gold'), ('eye_style', 'star'), ('brow', 'wavy')):
        with pytest.raises(pydantic.ValidationError):
            owl.Pose.model_validate({field: value})
