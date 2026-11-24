"""idle_<dir> for all eight directions: a slow breath, a blink where the face shows, a pulsing halo."""

from parts import DIRECTIONS, Pose, draw_ohm

SQUASH = [1.0, 1.02, 1.04, 1.04, 1.02, 1.0]  # the pebble swells on the inhale, base anchored
OPENNESS = [0.6, 0.6, 0.6, 0.6, 0.0, 0.6]  # the blink lands on frame 4
HALO_GLOW = [1, 2, 3, 3, 2, 1]
GEM = [1, 2, 3, 3, 2, 1]
HALO_DY = [0.0, 0.0, -1.0, -1.0, 0.0, 0.0]


def idle_animations():
    animations = []
    for direction in DIRECTIONS:
        frames = []
        for index in range(6):
            pose = Pose(
                direction=direction,
                squash=SQUASH[index],
                openness=OPENNESS[index],
                halo_glow=HALO_GLOW[index],
                gem=GEM[index],
                halo_dy=HALO_DY[index],
                eye_style='closed' if OPENNESS[index] == 0.0 else 'normal',
            )
            frames.append(draw_ohm(pose))
        animations.append((f'idle_{direction}', 0.3, frames))
    return animations
