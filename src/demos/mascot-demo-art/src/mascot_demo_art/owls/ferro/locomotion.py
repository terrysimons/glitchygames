"""Ferro locomotion: walk_<dir> (quick hop-waddle) and fly_<dir> (wingbeats), 6 frames, looping."""

from mascot_demo_art.owls.ferro.parts import DIRECTIONS, Pose, owl_rows

WALK_INTERVAL = 0.1
FLY_INTERVAL = 0.09

# Walk: a heavy, steady hop-waddle. Two hops per cycle: land (squash), rise, peak with both feet
# off the ground and the shadow shrunk. The body rolls from side to side with the hops and the
# tail and horns swing against the roll, so the walk still reads from behind.
LEFT_FOOT_STEP = (2.0, 1.0, 0.0, -2.0, -1.0, 0.0)
WALK_FOOT_LIFT = (0, 1, 3, 0, 1, 3)
WALK_BODY_OFFSET_Y = (1, -1, -3, 1, -1, -3)
WALK_BODY_OFFSET_X = (-1, -1, -1, 1, 1, 1)
WALK_HEAD_OFFSET_X = (1, 1, 0, -1, -1, 0)
WALK_BREATH = (1.0, 0.2, 0.0, 1.0, 0.2, 0.0)
WALK_HORNS = (-1.0, 0.0, 1.0, -1.0, 0.0, 1.0)

# Fly: a wide stroke from high up through level to a deep downstroke. The wing tip trails the
# stroke (sweep), the body rises on the downstroke and the tail and crest stream back.
WING_ANGLE = (64.0, 40.0, 8.0, -30.0, -50.0, -12.0)
WING_SWEEP = (0.5, -0.5, -1.5, -2.5, -2.0, -0.5)
FLY_BODY_OFFSET_Y = (-1, -1, -2, -3, -2, -1)
FLY_SHADOW = (0.6, 0.55, 0.45, 0.35, 0.4, 0.5)
FLY_CREST = (-1.0, -1.0, -1.5, -2.0, -2.0, -1.0)
FLY_TAIL_LIFT = (0.0, 0.0, -1.0, -2.0, -1.0, 0.0)


def walk_pose(frame_index: int) -> Pose:
    """Return the pose of a walk frame.

    Returns:
        The pose.
    """
    left_step = LEFT_FOOT_STEP[frame_index]
    return Pose(
        body_offset_x=WALK_BODY_OFFSET_X[frame_index],
        body_offset_y=WALK_BODY_OFFSET_Y[frame_index],
        head_offset_x=WALK_HEAD_OFFSET_X[frame_index],
        breath=WALK_BREATH[frame_index],
        left_foot_step=left_step,
        right_foot_step=-left_step,
        left_foot_lift=WALK_FOOT_LIFT[frame_index],
        right_foot_lift=WALK_FOOT_LIFT[frame_index],
        shadow=1.0 - 0.09 * WALK_FOOT_LIFT[frame_index],
        shadow_offset_x=WALK_BODY_OFFSET_X[frame_index],
        tail_sway=2.8,
        eye_left='open',
        eye_right='open',
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tuft_lift=WALK_HORNS[frame_index],
        glow=0.5,
        gem=0.7,
    )


def fly_pose(frame_index: int) -> Pose:
    """Return the pose of a fly frame.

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
        eye_left='open',
        eye_right='open',
        eye_phase=frame_index / 6.0,
        tail_phase=frame_index / 6.0,
        tail_lift=FLY_TAIL_LIFT[frame_index],
        tuft_lift=FLY_CREST[frame_index],
        glow=0.7,
        gem=0.8,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    """Return the module's animations: (namespace, frame interval, frames).

    Returns:
        The animations.
    """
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
