"""Diode locomotion: walk_<dir> (a stiff forward march on long legs) and fly_<dir> (wingbeats), 6 frames each."""

from parts import DIRECTIONS, Pose, render

WALK_INTERVAL = 0.11
FLY_INTERVAL = 0.09

LEFT_FOOT_STEP = (3.2, 1.6, -1.6, -3.2, -1.6, 1.6)
LEFT_LIFT = (0, 0, 0, 0, 2, 2)
RIGHT_LIFT = (0, 2, 2, 0, 0, 0)
WALK_BODY_DY = (0, -1, 0, 0, -1, 0)
WALK_BODY_DX = (0, 1, 0, 0, -1, 0)
WALK_TAIL = (-1.5, 0.0, 1.5, 1.5, 0.0, -1.5)
WALK_CREST = (0.0, 0.6, 0.0, 0.0, 0.6, 0.0)

WING_ANGLE = (64.0, 40.0, 8.0, -30.0, -48.0, -12.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-1, -1, -1, -2, -1, -1)
FLY_SHADOW = (0.65, 0.6, 0.5, 0.4, 0.45, 0.55)
FLY_TAIL_LIFT = (0, 0, 1, 2, 1, 0)


def walk_pose(frame_index: int) -> Pose:
    step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_dx=WALK_BODY_DX[frame_index],
        body_dy=WALK_BODY_DY[frame_index],
        head_dx=-WALK_BODY_DX[frame_index] * 0.0,
        foot_step=step,
        left_lift=LEFT_LIFT[frame_index],
        right_lift=RIGHT_LIFT[frame_index],
        tail_sway=WALK_TAIL[frame_index],
        tail_lift=1 if WALK_BODY_DY[frame_index] else 0,
        crest_lift=WALK_CREST[frame_index],
        shadow_dx=WALK_BODY_DX[frame_index],
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=7.6,
        wing_sweep=WING_SWEEP[frame_index],
        leg_tuck=2,
        shadow=FLY_SHADOW[frame_index],
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tail_spread=1.0,
        crest_lift=-1.2,
        band_glow=0.7,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = [
        (
            f'walk_{direction}',
            WALK_INTERVAL,
            [render(direction, walk_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    result += [
        (
            f'fly_{direction}',
            FLY_INTERVAL,
            [render(direction, fly_pose(index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    return result
