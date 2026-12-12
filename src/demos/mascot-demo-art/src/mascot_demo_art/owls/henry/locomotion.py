"""Henry locomotion: walk_<dir> (a dignified hop-waddle) and fly_<dir> (wingbeats), 6 frames each.

Walk is two hops per loop (frames 0-2 and 3-5): crouch, rise with one foot out, peak with both
feet off the ground. The body sways a pixel, the tail wags against the sway and the coil tufts
lag the hop, so the walk reads from behind even though no face shows there.
"""

import math
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.henry.owl import DIRECTIONS, TUFT_LENGTH, Pose, owl_rows

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

WALK_INTERVAL: Final = 0.11
FLY_INTERVAL: Final = 0.09
FRAME_COUNT: Final = 6

HOP_OFFSET_Y: Final = (0, -1, -2, 0, -1, -2)
LEFT_FOOT_STEP: Final = (2.0, 1.0, 0.0, -2.0, -1.0, 0.0)
LEFT_FOOT_LIFT: Final = (0, 0, 2, 0, 0, 0)
RIGHT_FOOT_LIFT: Final = (0, 0, 0, 0, 0, 2)
SWAY_OFFSET_X: Final = (0, -1, -1, 0, 1, 1)
TAIL_WAG: Final = (-2.0, -1.0, 1.0, 2.0, 1.0, -1.0)
# The head counter-sways on these frames
HEAD_SWAY_FRAMES: Final = frozenset({1, 4})

# Fly: a wide stroke from high up through level to a deep downstroke, tail and tufts streaming back.
WING_ANGLE: Final = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP: Final = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y: Final = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW: Final = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TUFT_SWEEP: Final = (36.0, 36.0, 42.0, 50.0, 46.0, 38.0)
FLY_TAIL_LIFT: Final = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_TAIL_SWING: Final = (0.0, 0.5, 1.0, 0.5, 0.0, -0.5)


def walk_pose(frame_index: int) -> Pose:
    """Return the walk pose for one frame.

    Returns:
        The pose.

    """
    hop = HOP_OFFSET_Y[frame_index]
    lag = math.sin(2.0 * math.pi * (frame_index / 3.0 - 0.2))
    return Pose(
        body_offset_x=SWAY_OFFSET_X[frame_index],
        body_offset_y=hop,
        head_offset_x=-SWAY_OFFSET_X[frame_index] if frame_index in HEAD_SWAY_FRAMES else 0,
        breath=1.0 if hop == 0 else 0.0,
        left_foot_step=LEFT_FOOT_STEP[frame_index],
        right_foot_step=-LEFT_FOOT_STEP[frame_index],
        left_foot_lift=LEFT_FOOT_LIFT[frame_index] + (1 if hop < 0 else 0),
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index] + (1 if hop < 0 else 0),
        shadow=1.0 + 0.1 * hop,
        shadow_offset_x=SWAY_OFFSET_X[frame_index],
        tuft_length_left=TUFT_LENGTH + 0.45 * hop,
        tuft_length_right=TUFT_LENGTH + 0.45 * hop,
        tuft_angle_left=7.0 * lag,
        tuft_angle_right=7.0 * lag,
        tuft_curl_left=-3.0 * lag,
        tuft_curl_right=3.0 * lag,
        coil_phase=frame_index / 6.0 * 0.5,
        tail_swing=TAIL_WAG[frame_index],
        tail_lift=1.0 if hop == 0 else 0.0,
        monocle_glint=-1.0,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the fly pose for one frame.

    Returns:
        The pose.

    """
    return Pose(
        body_offset_y=FLY_BODY_OFFSET_Y[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=9.5,
        wing_chord=8.5,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tuft_sweep=FLY_TUFT_SWEEP[frame_index],
        tuft_length_left=5.4,
        tuft_length_right=5.4,
        tuft_curl_left=-2.0,
        tuft_curl_right=2.0,
        coil_phase=frame_index / 6.0,
        tail_swing=FLY_TAIL_SWING[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        eye_lid=0.15,
    )


def animations() -> list[Animation]:
    """Return the eight walk and eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    walks: list[Animation] = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    flights: list[Animation] = [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(index)) for index in range(FRAME_COUNT)],
        )
        for direction in DIRECTIONS
    ]
    return walks + flights
