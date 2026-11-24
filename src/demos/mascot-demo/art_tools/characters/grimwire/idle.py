"""idle_<dir> for all eight directions: breathing, a blink where the face shows, rune pulse."""

from owl import DIRECTIONS, Pose, draw_owl

BREATH = [0, 0, -1, -1, -1, 0]  # head rises on the inhale
OPENNESS = [4, 4, 4, 4, 0, 3]  # the blink lands on frame 4
RUNE = [2, 2, 3, 3, 3, 2]
WIGGLE = [0, 0, 0, 1, 1, 0]


def idle_animations():
    animations = []
    for direction in DIRECTIONS:
        frames = []
        for index in range(6):
            pose = Pose(direction=direction, head_dy=BREATH[index], tuft_wiggle=WIGGLE[index])
            frames.append(
                draw_owl(
                    pose,
                    openness=OPENNESS[index],
                    rune_intensity=RUNE[index],
                    brightness=3 if OPENNESS[index] and RUNE[index] == 3 else 2,
                )
            )
        animations.append((f'idle_{direction}', 0.3, frames))
    return animations
