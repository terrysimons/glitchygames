"""Triode locomotion: walk_<dir> (hop-waddle) and fly_<dir> (wingbeats), 6 frames each, looping."""

import math

from owl import DIRECTIONS, YAW, Pose, owl_rows

WALK_INTERVAL = 0.12
FLY_INTERVAL = 0.1

# Walk: feet swap places over the cycle (a foot is lifted while it swings forward), the body
# bobs one pixel on each passing step and rocks side to side like a waddle.
LEFT_FOOT_STEP = (2.5, 1.0, -1.0, -2.5, -1.0, 1.0)
LEFT_FOOT_LIFT = (0, 0, 0, 0, 2, 2)
RIGHT_FOOT_LIFT = (0, 2, 2, 0, 0, 0)
WALK_BODY_DY = (0, -1, 0, 0, -1, 0)
WALK_BODY_DX = (0, -1, -1, 0, 1, 1)
WALK_HEAD_DX = (0, 1, 1, 0, -1, -1)  # the head counter-sways against the body
WALK_BREATH = (0.2, 0.0, 0.2, 0.2, 0.0, 0.2)

# Fly: wings go from up, through level, to a full downstroke and back; the body rises on the
# downstroke. The head clears the frame top by only 1-2 px, so the lift is small and the
# shrunken shadow does the rest of the work of reading as height.
WING_ANGLE = (60.0, 38.0, 8.0, -30.0, -50.0, -5.0)
FLY_BODY_DY = (-1, -1, -1, -2, -2, -1)
FLY_SHADOW = (0.55, 0.5, 0.45, 0.35, 0.35, 0.45)
FLY_GLOW = (0.6, 0.6, 0.7, 0.85, 0.85, 0.7)
FLY_TUFT_LIFT = (-1.0, -1.0, -1.0, -2.0, -2.0, -1.0)  # tufts stream back on the downstroke


def wing_span_for(direction: str) -> float:
    """Spread wings clip in the front and back views: shorter there, longer in side views."""
    sideways = abs(math.sin(math.radians(YAW[direction])))
    return 9.0 + 2.5 * sideways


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
        glow=0.5,
        gem=0.7,
    )


def fly_pose(direction: str, frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=wing_span_for(direction),
        wing_chord=6.5,
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        glow=FLY_GLOW[frame_index],
        gem=0.8,
        tuft_lift=FLY_TUFT_LIFT[frame_index],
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
            [owl_rows(direction, fly_pose(direction, index)) for index in range(6)],
        )
        for direction in DIRECTIONS
    ]
    return result
