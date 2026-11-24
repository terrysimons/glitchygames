"""Farad locomotion: walk_<dir> (a waddling hop) and fly_<dir> (foil wingbeats), 6 frames each.

Walk is two hops per loop, alternating sides: land (can squashed, tilted), rise, apex (the
whole can clears the ground, shadow shrinks). The hop is big enough to read from behind.
Fly lifts the can, tucks the feet, streams the brass leads and flares the vent tabs.
"""

from owl import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.11
FLY_INTERVAL = 0.09

WALK_BODY_DY = (1, -1, -3, 1, -1, -3)
WALK_SQUASH = (2.0, 0.0, -0.8, 2.0, 0.0, -0.8)
WALK_LEAN = (-1.0, -1.5, -1.0, 1.0, 1.5, 1.0)
WALK_BODY_DX = (0, 0, 0, 0, 0, 0)
WALK_TUFT = (0.0, 1.0, 2.0, 0.0, 1.0, 2.0)
WALK_SHADOW = (1.0, 0.85, 0.7, 1.0, 0.85, 0.7)
LEFT_STEP = (2.0, 1.0, 0.0, -2.0, -1.0, 0.0)
LEFT_LIFT = (0, 0, 0, 0, 2, 3)
RIGHT_LIFT = (0, 2, 3, 0, 0, 0)

WING_ANGLE = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_DY = (-2, -2, -3, -4, -3, -2)
FLY_SHADOW = (0.65, 0.6, 0.5, 0.4, 0.45, 0.55)
FLY_TUFT = (-1.0, 0.0, 1.0, 3.0, 2.0, 0.0)
FLY_TAIL_LIFT = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)
FLY_SQUASH = (-0.5, 0.0, 0.3, 0.8, 0.3, 0.0)


def walk_pose(frame_index: int) -> Pose:
    step = LEFT_STEP[frame_index]
    return Pose(
        body_dx=WALK_BODY_DX[frame_index],
        body_dy=WALK_BODY_DY[frame_index],
        squash=WALK_SQUASH[frame_index],
        lean=WALK_LEAN[frame_index],
        left_foot_step=step,
        right_foot_step=-step,
        left_foot_lift=LEFT_LIFT[frame_index],
        right_foot_lift=RIGHT_LIFT[frame_index],
        tuft_lift=WALK_TUFT[frame_index],
        shadow=WALK_SHADOW[frame_index],
        tail_phase=frame_index / 3.0,
        charge=0.5 + 0.1 * (frame_index % 3),
    )


def fly_pose(frame_index: int) -> Pose:
    return Pose(
        body_dy=FLY_BODY_DY[frame_index],
        squash=FLY_SQUASH[frame_index],
        wings='spread',
        wing_angle=WING_ANGLE[frame_index],
        wing_span=6.6,
        wing_chord=8.0,
        wing_sweep=WING_SWEEP[frame_index],
        feet=False,
        shadow=FLY_SHADOW[frame_index],
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_TUFT[frame_index],
        charge=0.8,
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
