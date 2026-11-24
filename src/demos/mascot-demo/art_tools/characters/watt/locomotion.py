"""Watt locomotion: walk_<dir> (a stocky hop-waddle) and fly_<dir> (wingbeats), 6 frames each, looping."""

from owl import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.12
FLY_INTERVAL = 0.1

# Walk: a plump little hop on every step. The body rises 2 px with both feet off the ground, the
# tail swings the other way, and the head bobs against the body, so it differs from idle even from
# behind.
LEFT_FOOT_STEP = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT = (0, 1, 2, 0, 0, 0)
RIGHT_FOOT_LIFT = (0, 0, 0, 0, 1, 2)
WALK_BODY_DY = (0, -1, -2, 0, -1, -2)
WALK_BODY_DX = (0, -1, -1, 0, 1, 1)
WALK_HEAD_DX = (0, 1, 1, 0, -1, -1)
WALK_HEAD_DY = (0, 0, 1, 0, 0, 1)
WALK_BREATH = (0.6, 0.0, 0.0, 0.6, 0.0, 0.0)
WALK_TAIL_SWAY = (2.0, 1.0, -1.0, -2.0, -1.0, 1.0)
WALK_SHADOW = (1.0, 0.85, 0.7, 1.0, 0.85, 0.7)

# Fly: a wide stroke from high up through level to a deep downstroke; the body rises on the
# downstroke and the tail trails.
WING_ANGLE = (46.0, 28.0, 6.0, -28.0, -46.0, -14.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_TAIL_LIFT = (1.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_TAIL_SWAY = (0.0, 1.0, 0.0, -1.0, 0.0, 1.0)


def walk_pose(frame_index: int) -> Pose:
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_dx=WALK_BODY_DX[frame_index],
        body_dy=WALK_BODY_DY[frame_index],
        head_dx=WALK_HEAD_DX[frame_index],
        head_dy=WALK_HEAD_DY[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=LEFT_FOOT_LIFT[frame_index],
        right_foot_lift=RIGHT_FOOT_LIFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        shadow_dx=WALK_BODY_DX[frame_index],
        eye_left='open',
        eye_right='open',
        tail_sway=WALK_TAIL_SWAY[frame_index],
        gem=0.5 + 0.2 * (frame_index % 2),
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=8.6,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        eye_left='wide',
        eye_right='wide',
        brow_raise=1,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_sway=FLY_TAIL_SWAY[frame_index],
        gem=0.75,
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
