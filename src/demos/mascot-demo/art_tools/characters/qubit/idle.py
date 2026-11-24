"""idle_<dir> for all eight directions: a slow breath, a blink, the state flicker, the orbiting sphere."""

from parts import DIRECTIONS, Pose, draw_qubit

SQUASH = [1.0, 1.02, 1.04, 1.04, 1.02, 1.0]
STATE = [0.0, 0.0, 0.0, 0.5, 1.0, 1.0, 1.0, 0.5]  # indexed by (frame * 8 // 6 style) below
FLICKER = [0.0, 0.0, 0.5, 1.0, 1.0, 0.5]  # one full cyan -> amber -> cyan cycle over the loop
OPENNESS = [1.0, 1.0, 1.0, 1.0, 0.0, 1.0]
TUFT = [0.0, 0.0, 0.5, 1.0, 0.5, 0.0]


def idle_animations():
    animations = []
    for direction in DIRECTIONS:
        frames = []
        for index in range(6):
            blink = OPENNESS[index] == 0.0
            frames.append(
                draw_qubit(
                    Pose(
                        direction=direction,
                        squash=SQUASH[index],
                        state=FLICKER[index],
                        orbit=index * 60.0 + 20,
                        openness=OPENNESS[index],
                        eye_style='closed' if blink else 'normal',
                        tuft_dy=TUFT[index],
                        tail_swing=[0, 0, 1, 1, 0, -1][index],
                        ghost_dy=[-1, -1, -2, -2, -1, -1][index],
                    )
                )
            )
        animations.append((f'idle_{direction}', 0.25, frames))
    return animations
