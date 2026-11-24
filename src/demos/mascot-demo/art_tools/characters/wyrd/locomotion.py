"""Wyrd locomotion: walk_<dir> (a grave, wide hop-waddle) and fly_<dir> (slow wingbeats), 6 frames each, looping."""

from owl import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.14
FLY_INTERVAL = 0.11

# Walk: a clear two-pixel hop on each step (so it reads from behind too), head lagging the body,
# tail swinging, gold threads whipping.
LEFT_FOOT_STEP = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT = (0, 2, 2, 0, 0, 0)
WALK_BODY_DY = (0, -2, -1, 0, -2, -1)
WALK_BODY_DX = (0, -1, -1, 0, 1, 1)
WALK_HEAD_DX = (0, 1, 1, 0, -1, -1)
WALK_SHADOW = (1.0, 0.8, 0.9, 1.0, 0.8, 0.9)

# Fly: a broad slow stroke from high up through level to a deep downstroke; the body rises on
# the downstroke and the tail and threads stream back.
WING_ANGLE = (44.0, 30.0, 8.0, -26.0, -44.0, -12.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TAIL_LIFT = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)


def walk_pose(frame_index: int) -> Pose:
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_dx=WALK_BODY_DX[frame_index],
        body_dy=WALK_BODY_DY[frame_index],
        head_dx=WALK_HEAD_DX[frame_index],
        breath=0.2,
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_dx=WALK_BODY_DX[frame_index],
        thread_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_sway=2.0,
        gem=0.7,
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=8.5,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        eye_left='slit' if frame_index in (3, 4) else 'open',
        eye_right='slit' if frame_index in (3, 4) else 'open',
        thread_phase=frame_index / 6.0,
        thread=1.3,
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        glow=0.5,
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
