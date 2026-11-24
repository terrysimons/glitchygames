"""Henry locomotion: walk_<dir> (a dignified hop-waddle) and fly_<dir> (wingbeats), 6 frames each.

Walk is two hops per loop (frames 0-2 and 3-5): crouch, rise with one foot out, peak with both
feet off the ground. The body sways a pixel, the tail wags against the sway and the coil tufts
lag the hop, so the walk reads from behind even though no face shows there.
"""

import math

from owl import DIRECTIONS, TUFT_LENGTH, Pose, owl_rows

WALK_INTERVAL = 0.11
FLY_INTERVAL = 0.09

HOP_DY = (0, -1, -2, 0, -1, -2)
LEFT_FOOT_STEP = (2.0, 1.0, 0.0, -2.0, -1.0, 0.0)
LEFT_FOOT_LIFT = (0, 0, 2, 0, 0, 0)
RIGHT_FOOT_LIFT = (0, 0, 0, 0, 0, 2)
SWAY_DX = (0, -1, -1, 0, 1, 1)
TAIL_WAG = (-2.0, -1.0, 1.0, 2.0, 1.0, -1.0)

# Fly: a wide stroke from high up through level to a deep downstroke, tail and tufts streaming back.
WING_ANGLE = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TUFT_SWEEP = (36.0, 36.0, 42.0, 50.0, 46.0, 38.0)
FLY_TAIL_LIFT = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)


def walk_pose(frame_index: int) -> Pose:
    dy = HOP_DY[frame_index]
    lag = math.sin(2.0 * math.pi * (frame_index / 3.0 - 0.2))
    return Pose(
        body_dx=SWAY_DX[frame_index],
        body_dy=dy,
        head_dx=-SWAY_DX[frame_index] if frame_index in (1, 4) else 0,
        breath=1.0 if dy == 0 else 0.0,
        left_foot_step=LEFT_FOOT_STEP[frame_index],
        right_foot_step=-LEFT_FOOT_STEP[frame_index],
        left_foot_lift=LEFT_FOOT_LIFT[frame_index] + (1 if dy < 0 else 0),
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index] + (1 if dy < 0 else 0),
        shadow=1.0 + 0.1 * dy,
        shadow_dx=SWAY_DX[frame_index],
        tuft_length_left=TUFT_LENGTH + 0.45 * dy,
        tuft_length_right=TUFT_LENGTH + 0.45 * dy,
        tuft_angle_left=7.0 * lag,
        tuft_angle_right=7.0 * lag,
        tuft_curl_left=-3.0 * lag,
        tuft_curl_right=3.0 * lag,
        coil_phase=frame_index / 6.0 * 0.5,
        tail_swing=TAIL_WAG[frame_index],
        tail_lift=1.0 if dy == 0 else 0.0,
        monocle_glint=-1.0,
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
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
        tail_swing=(0.0, 0.5, 1.0, 0.5, 0.0, -0.5)[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        eye_lid=0.15,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [owl_rows(direction, walk_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [owl_rows(direction, fly_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    return result
