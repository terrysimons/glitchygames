"""Walk (an owl's hop-waddle) and fly (wingbeat, lifted body, shadow) for all eight directions."""

import math

import owl

WALK_INTERVAL = 0.1
FLY_INTERVAL = 0.09
WALK_LIFT = (0.0, -1.0, -1.0, -1.0, 0.0, 0.0)
WALK_SWAY = (-1, -1, 0, 1, 1, 0)
WALK_FOOT_LEFT = (0, 2, 2, 0, 0, 0)
WALK_FOOT_RIGHT = (0, 0, 0, 0, 2, 2)
WALK_TAIL = (12, 8, 0, -12, -8, 0)
WALK_WING = (-80, -70, -62, -80, -70, -62)
FLY_WING_ANGLES = (64, 38, 6, -30, -50, -14)
FLY_LIFT = (-2.0, -3.0, -2.0, -1.0, -1.0, -2.0)
SYMBOLS = ('plus', 'star', 'moon', 'hourglass', 'cross', 'ring')


def walk_pose(direction: str, index: int) -> owl.Pose:
    theta = owl.DIRECTION_ANGLES[direction]
    cos_t = math.cos(math.radians(theta))
    mirror = 1 if cos_t > -0.2 else -1
    return owl.Pose(
        theta=theta,
        lift=WALK_LIFT[index],
        body_dx=WALK_SWAY[index] * (1 if cos_t > -0.2 else 1),
        squash=0.8 if WALK_LIFT[index] == 0 and index in (0, 4) else 0.0,
        head_dx=WALK_SWAY[index] * 0.0,
        wing_left=WALK_WING[index],
        wing_right=WALK_WING[(index + 3) % 6],
        wing_spread=16.0,
        tail_swing=WALK_TAIL[index] * mirror,
        crest_angle=-WALK_TAIL[index] * 0.6,
        foot_left_lift=WALK_FOOT_LEFT[index],
        foot_right_lift=WALK_FOOT_RIGHT[index],
        symbol_left=SYMBOLS[index],
        symbol_right=SYMBOLS[index],
        lid=0.0,
    )


def fly_pose(direction: str, index: int) -> owl.Pose:
    theta = owl.DIRECTION_ANGLES[direction]
    cos_t = math.cos(math.radians(theta))
    sin_t = math.sin(math.radians(theta))
    angle = FLY_WING_ANGLES[index]
    if cos_t > 0.5:
        mode = 'cream'
    elif cos_t < -0.5:
        mode = 'red'
    else:
        mode = 'alternate'
    downstroke = angle < -10
    return owl.Pose(
        theta=theta,
        lift=FLY_LIFT[index],
        wing_left=angle,
        wing_right=angle,
        wing_back=0.75,
        wing_length=11.0 - 2.5 * abs(cos_t),
        wing_spread=21.0,
        wing_width=6.4,
        wing_shoulder=4.8,
        wing_far_offset=14.0,
        wing_cards=3,
        wing_mode=mode,
        tail_swing=(6 if downstroke else -4) * (1 if sin_t >= 0 else -1),
        tail_length=5.0,
        crest_length=2.8,
        crest_spread=40.0,
        crest_angle=(-10 if downstroke else 8),
        feet_tucked=True,
        shadow_width=6.5 + (1.0 if angle > 0 else 0.0),
        symbol_left=SYMBOLS[index],
        symbol_right=SYMBOLS[index],
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = []
    for direction in owl.DIRECTIONS:
        walk = [owl.render(walk_pose(direction, index)) for index in range(6)]
        result.append((f'walk_{direction}', WALK_INTERVAL, walk))
    for direction in owl.DIRECTIONS:
        fly = [owl.render(fly_pose(direction, index)) for index in range(6)]
        result.append((f'fly_{direction}', FLY_INTERVAL, fly))
    return result
