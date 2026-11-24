"""Argent locomotion: walk_<dir> (a slippery hop that pools on landing) and fly_<dir> (wingbeats), 6 frames each, looping."""

from owl import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.1
FLY_INTERVAL = 0.09

# Walk: quick little steps, a bigger bob than a calm owl, tail rippling, waveforms scrolling.
LEFT_FOOT_STEP = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT = (0, 2, 2, 0, 0, 0)
WALK_BODY_DY = (0, -2, 0, 0, -2, 0)
WALK_BODY_DX = (0, -1, -1, 0, 1, 1)
WALK_HEAD_DX = (0, 1, 1, 0, -1, -1)
WALK_BREATH = (0.9, 0.0, 0.3, 0.9, 0.0, 0.3)  # squashes wide on each landing

# Fly: a wide stroke from high up through level to a deep downstroke. The wing tip trails the
# stroke (sweep), the body rises on the downstroke and the tail and crest stream back.
WING_ANGLE = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_CREST = (-1.0, -1.0, -1.5, -2.0, -2.0, -1.0)
FLY_TAIL_LIFT = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)


def walk_pose(frame_index: int) -> Pose:
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_dx=WALK_BODY_DX[frame_index],
        body_dy=WALK_BODY_DY[frame_index],
        head_dx=WALK_HEAD_DX[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow_dx=WALK_BODY_DX[frame_index],
        eye_left='sine_fast',
        eye_right='sine_fast',
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=(-1.0, 1.0, 0.0, -1.0, 1.0, 0.0)[frame_index],
        bead_phase=frame_index / 6.0,
        shadow=(1.0, 0.7, 0.9, 1.0, 0.7, 0.9)[frame_index],
        ripple=(0.2, -1.0, 0.7, 0.2, -1.0, 0.7)[frame_index],
        glow=0.5,
        gem=0.7,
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
        eye_left='sine_fast',
        eye_right='sine_fast',
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_CREST[frame_index],
        bead_phase=frame_index / 6.0,
        glow=0.7,
        gem=0.8,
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
