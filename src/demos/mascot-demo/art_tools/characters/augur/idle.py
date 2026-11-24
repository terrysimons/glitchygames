"""Idle animations: breathing, a symbol cycling in the eyes, one blink, crest and tail sway."""

import owl

FRAME_INTERVAL = 0.2
FRAME_COUNT = 6
BREATH = (0.0, 0.3, 0.6, 0.6, 0.3, 0.0)
SWAY = (0, 3, 5, 3, 0, -3)
BLINK_FRAME = 4


def idle_pose(direction: str, index: int) -> owl.Pose:
    symbol = owl.SYMBOL_CYCLE[index % len(owl.SYMBOL_CYCLE)]
    return owl.Pose(
        wing_spread=16.0,
        theta=owl.DIRECTION_ANGLES[direction],
        squash=BREATH[index],
        head_dy=0 if index in (2, 3) else 0,
        crest_angle=SWAY[index] * 0.8,
        tail_swing=SWAY[index],
        symbol_left=symbol,
        symbol_right=symbol,
        lid=1.0 if index == BLINK_FRAME else 0.0,
        foot_left_lift=0,
    )


def animations() -> list[tuple[str, float, list[list[str]]]]:
    result = []
    for direction in owl.DIRECTIONS:
        frames = [owl.render(idle_pose(direction, index)) for index in range(FRAME_COUNT)]
        result.append((f'idle_{direction}', FRAME_INTERVAL, frames))
    return result
