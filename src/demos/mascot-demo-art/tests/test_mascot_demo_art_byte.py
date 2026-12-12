"""Byte's drawing options that no shipped frame uses, each drawn and shown to change the owl.

The shipped frames are rebuilt byte for byte in test_mascot_demo_art.py; these draw what an emote
could ask for that none does yet, so the code that draws it stays tested.
"""

from __future__ import annotations

import pydantic
import pytest

from mascot_demo_art.owls.byte import parts


def test_no_feet_leaves_the_feet_off():
    """``feet=False`` (a hovering owl) draws no feet: the frame differs from the default."""
    assert parts.owl_rows(direction='s', pose=parts.Pose(feet=False)) != parts.owl_rows(
        direction='s', pose=parts.Pose()
    )


def test_an_unknown_eye_state_or_mouth_is_refused():
    """An eye state or mouth Byte does not draw is refused, never drawn as another."""
    for field, value in (('eyes', 'starry'), ('mouth', 'grin')):
        with pytest.raises(pydantic.ValidationError):
            parts.Pose.model_validate({field: value})
