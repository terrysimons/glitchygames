"""walk_<dir> and fly_<dir> for all eight directions: a hop-waddle and wingbeats.

Each flight frame has a shadow beneath.

No new colors: the base palette is enough.  Flight keeps the head near its rest height (the tuft
sparks live on rows 0-1) and lifts the body, tucks the feet and shrinks the ground shadow instead.
"""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.grimwire.owl import (
    DIRECTIONS,
    Direction,
    Look,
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

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation

FRAME_COUNT: Final = 6
WALK_INTERVAL: Final = 0.12
FLY_INTERVAL: Final = 0.1

# Walk: a hop-waddle.  Left foot lifts, plants; right foot lifts, plants.  The body bobs on
# the lifts.
WALK_BODY_OFFSET_Y: Final = (0, -1, 0, 0, -1, 0)
WALK_LEFT_LIFT: Final = (0, 2, 1, 0, 0, 0)
WALK_RIGHT_LIFT: Final = (0, 0, 0, 0, 2, 1)
WALK_HEAD_OFFSET_X: Final = (0, 0, 0, 0, 0, 0)
WALK_WIGGLE: Final = (0, 1, 1, 0, 1, 1)

# Fly: wingbeat down-stroke then up-stroke.  flap +1 tips up, -1 tips down.
FLY_FLAP: Final = (0.9, 0.45, -0.2, -0.65, -0.3, 0.45)
FLY_BODY_OFFSET_Y: Final = (-2, -3, -3, -3, -2, -1)  # body rises on the down-stroke
FLY_SHADOW_RADIUS: Final = (7.5, 6.5, 6.5, 6.5, 7.5, 8.5)
FLY_WIGGLE: Final = (0, 1, 1, 0, 1, 1)
FLY_FOOT_LIFT: Final = 3
FLY_SHADOW_CENTER_Y: Final = 30.6
FLY_SHADOW_RADIUS_Y: Final = 1.3
FLY_HEAD_REST_OFFSET_Y: Final = -1  # the head's net height in flight


def walk_frames(direction: Direction) -> list[list[str]]:
    """Return the walk frames of one direction.

    Returns:
        The frames, each the owl's FRAME's rows of glyphs.

    """
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            direction=direction,
            body_offset_y=WALK_BODY_OFFSET_Y[index],
            head_offset_y=0,
            head_offset_x=WALK_HEAD_OFFSET_X[index],
            tuft_wiggle=WALK_WIGGLE[index],
            left_foot_lift=WALK_LEFT_LIFT[index],
            right_foot_lift=WALK_RIGHT_LIFT[index],
        )
        look = Look(openness=4, brightness=2, rune_intensity=2, halo=1)
        frames.append(draw_owl(pose, look=look, wings='folded'))
    return frames


def fly_frames(direction: Direction) -> list[list[str]]:
    """Return the flight frames of one direction.

    Returns:
        The frames, each the owl's FRAME's rows of glyphs.

    """
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        body_offset_y = FLY_BODY_OFFSET_Y[index]
        # the head holds its rest height (net -1) so the tuft sparks keep rows 0-1; the body bobs
        # under it
        pose = Pose(
            direction=direction,
            body_offset_y=body_offset_y,
            head_offset_y=FLY_HEAD_REST_OFFSET_Y - body_offset_y,
            tuft_wiggle=FLY_WIGGLE[index],
            left_foot_lift=FLY_FOOT_LIFT,
            right_foot_lift=FLY_FOOT_LIFT,
        )
        canvas = new_canvas(direction)
        draw_shadow(
            canvas,
            center_y=FLY_SHADOW_CENTER_Y,
            radius_x=FLY_SHADOW_RADIUS[index],
            radius_y=FLY_SHADOW_RADIUS_Y,
        )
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


def animations() -> list[Animation]:
    """Return the eight walk and the eight fly animations.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    result: list[Animation] = [
        (f'walk_{direction}', WALK_INTERVAL, walk_frames(direction)) for direction in DIRECTIONS
    ]
    result += [
        (f'fly_{direction}', FLY_INTERVAL, fly_frames(direction)) for direction in DIRECTIONS
    ]
    return result
