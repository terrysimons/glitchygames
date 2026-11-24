"""walk_<dir> and fly_<dir> for all eight directions (owl hop-waddle, wingbeats with a shadow beneath).

No new colors: the base palette is enough.  Flight keeps the head near its rest height (the tuft
sparks live on rows 0-1) and lifts the body, tucks the feet and shrinks the ground shadow instead.
"""

from owl import (
    DIRECTIONS,
    Pose,
    draw_back_gem,
    draw_beak,
    draw_body,
    draw_brows,
    draw_chest,
    draw_ear_tufts,
    draw_eyes,
    draw_feet,
    draw_head,
    draw_owl,
    draw_rune,
    draw_shadow,
    draw_tail,
    draw_wings_spread,
    finish,
    new_canvas,
)

WALK_INTERVAL = 0.12
FLY_INTERVAL = 0.1

# Walk: a hop-waddle.  Left foot lifts, plants; right foot lifts, plants.  The body bobs on the lifts.
WALK_BODY_DY = [0, -1, 0, 0, -1, 0]
WALK_LEFT_LIFT = [0, 2, 1, 0, 0, 0]
WALK_RIGHT_LIFT = [0, 0, 0, 0, 2, 1]
WALK_HEAD_DX = [0, 0, 0, 0, 0, 0]
WALK_WIGGLE = [0, 1, 1, 0, 1, 1]

# Fly: wingbeat down-stroke then up-stroke.  flap +1 tips up, -1 tips down.
FLY_FLAP = [0.9, 0.45, -0.2, -0.65, -0.3, 0.45]
FLY_BODY_DY = [-2, -3, -3, -3, -2, -1]  # body rises on the down-stroke
FLY_SHADOW_RADIUS = [7.5, 6.5, 6.5, 6.5, 7.5, 8.5]
FLY_WIGGLE = [0, 1, 1, 0, 1, 1]


def walk_frames(direction):
    frames = []
    for index in range(6):
        pose = Pose(
            direction=direction,
            body_dy=WALK_BODY_DY[index],
            head_dy=0,
            head_dx=WALK_HEAD_DX[index],
            tuft_wiggle=WALK_WIGGLE[index],
            left_foot_lift=WALK_LEFT_LIFT[index],
            right_foot_lift=WALK_RIGHT_LIFT[index],
        )
        frames.append(
            draw_owl(pose, openness=4, brightness=2, rune_intensity=2, halo=1, wings='folded')
        )
    return frames


def fly_frames(direction):
    frames = []
    for index in range(6):
        body_dy = FLY_BODY_DY[index]
        # the head holds its rest height (net -1) so the tuft sparks keep rows 0-1; the body bobs under it
        pose = Pose(
            direction=direction,
            body_dy=body_dy,
            head_dy=-1 - body_dy,
            tuft_wiggle=FLY_WIGGLE[index],
            left_foot_lift=3,
            right_foot_lift=3,
        )
        canvas = new_canvas(direction)
        draw_shadow(canvas, center_y=30.6, radius_x=FLY_SHADOW_RADIUS[index], radius_y=1.3)
        draw_tail(canvas, pose)
        draw_body(canvas, pose)
        draw_chest(canvas, pose)
        draw_rune(canvas, pose, intensity=3)
        draw_back_gem(canvas, pose, intensity=3)
        draw_feet(canvas, pose)
        draw_wings_spread(canvas, pose, flap=FLY_FLAP[index])
        draw_head(canvas, pose)
        draw_eyes(canvas, pose, openness=4, brightness=3)
        draw_brows(canvas, pose, slant=1)
        draw_beak(canvas, pose)
        draw_ear_tufts(canvas, pose)
        frames.append(finish(canvas, halo=1))
    return frames


def animations():
    result = [
        (f'walk_{direction}', WALK_INTERVAL, walk_frames(direction)) for direction in DIRECTIONS
    ]
    result += [
        (f'fly_{direction}', FLY_INTERVAL, fly_frames(direction)) for direction in DIRECTIONS
    ]
    return result
