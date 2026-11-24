"""emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea (all facing the viewer)."""

from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.qubit.parts import (
    ANGER,
    BULB,
    SPARK_DOT,
    STEAM,
    ZED,
    ZED_SMALL,
    Pose,
    draw_qubit,
    spin,
    stamp,
)

if TYPE_CHECKING:
    from mascot_demo_art.owl_sprite import Animation, Frame
    from mascot_demo_art.owls.qubit.parts import Canvas, Overlay

FRAME_COUNT: Final = 8
TEAR_DROP: Final = ['q']
TEAR_PAIR: Final = ['q', 'Q']
ANGER_ALTERNATE: Final = ['U.U', '.U.', 'U.U']
STEAM_SMALL: Final = ['.q.']
BULB_SMALL: Final = ['..v..', '.vVv.', '..v..']
IDEA_SPARK: Final = ['v']

# Sad: slow tears
SAD_SQUASH: Final = (0.95, 0.94, 0.93, 0.94, 0.95, 0.96, 0.96, 0.95)
SAD_STATE: Final = (0.0, 0.0, 0.0, 0.25, 0.0, 0.0, 0.0, 0.0)
SAD_SWAY: Final = (0, 0.5, 1, 0.5, 0, -0.5, -1, -0.5)
SAD_ORBIT_START_DEGREES: Final = 200
SAD_ORBIT_RADIUS: Final = 8.0
SAD_GHOST_OFFSET_X: Final = 3.0
SAD_GHOST_BOB_PHASE: Final = 2
TEARS_PER_SIDE: Final = 2
TEAR_STEPS: Final = 8
TEAR_LAST_STEP: Final = 7
TEAR_WIDEN_AFTER_STEP: Final = 4
TEAR_TOP: Final = 16
TEAR_FALL: Final = 1.3
TEAR_SIDE_DISTANCE: Final = 4.4

# Angry: a shake, steam
ANGRY_SHAKE: Final = (0, 1, -1, 1, 0, -1, 1, -1)
ANGRY_BEAK_FRAMES: Final = frozenset({2, 3, 6, 7})
ANGRY_ORBIT_RADIUS: Final = 10.0
ANGER_X: Final = 23
ANGER_Y: Final = 3
STEAM_SIDE_DISTANCE: Final = 9.5
STEAM_TOP: Final = 12
STEAM_RISE: Final = 1.2
STEAM_PHASES: Final = 8
STEAM_VISIBLE_PHASES: Final = 6
STEAM_FULL_PHASES: Final = 3

# Sleepy: drifting Zs
SLEEPY_SQUASH: Final = (1.0, 1.01, 1.02, 1.03, 1.02, 1.01, 1.0, 0.99)
SLEEPY_SWAY: Final = (0, 0.5, 1, 1.5, 1, 0.5, 0, 0)
SLEEPY_STATE: Final = (0.0, 0.0, 0.0, 0.0, 0.25, 0.5, 0.25, 0.0)
SLEEPY_ORBIT_START_DEGREES: Final = 90
SLEEPY_ORBIT_RADIUS: Final = 9.0
# The eyes open a crack on these frames
DROWSY_FRAMES: Final = frozenset({3, 4})
ZED_MARKS: Final = 2
ZED_PHASES: Final = 8
ZED_LEFT: Final = 22
ZED_DRIFT: Final = 0.5
ZED_TOP: Final = 9
ZED_RISE: Final = 1.1
ZED_FULL_PHASES: Final = 4

# Thinking: three dots light in turn, like a loading indicator
THINKING_GHOST_OFFSET_X: Final = (5, 4, 3, 4, 5, 4, 3, 4)
THINKING_STATE: Final = (0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5)
THINKING_TUFT: Final = (1, 0, 1, 0, 1, 0, 1, 0)
DOTS: Final = 3
# Every dot lights on this step
ALL_LIT: Final = 3
DOTS_LEFT: Final = 12
DOTS_SPACING: Final = 4
DOTS_ROW: Final = 1

# Idea: a light bulb
IDEA_HOP: Final = (0, 0, -1, -2, -2, -1, 0, 0)
IDEA_STATE: Final = (0.0, 0.0, 0.5, 1.0, 0.5, 1.0, 0.5, 0.0)
IDEA_GHOST_OFFSET_X: Final = (5, 5, 4, 2, 0, 2, 4, 5)
IDEA_ORBIT_RADIUS: Final = 10.0
IDEA_PEAK_FRAMES: Final = frozenset({3, 4})
IDEA_GLOW_FRAMES: Final = frozenset({3, 4, 5})
# The bulb switches on in two stages, its rays follow
BULB_FIRST_FRAME: Final = 2
BULB_FULL_FRAME: Final = 3
RAYS_FIRST_FRAME: Final = 4
RAY_SPOTS: Final = ((20, 3), (20, 8), (29, 2), (29, 8))
BULB_X: Final = 22
BULB_FULL_Y: Final = 1
BULB_SMALL_Y: Final = 3
GLOW_SPOTS: Final = ((18, 1), (30, 5))
IDEA_LOOK_UP_BEFORE: Final = 3


def tear_overlay(index: int) -> Overlay:
    """Return the overlay of falling tears for one sad frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for side in (-1, 1):
            for drop in range(TEARS_PER_SIDE):
                step = (index + drop * 4 + (2 if side > 0 else 0)) % TEAR_STEPS
                y = TEAR_TOP + step * TEAR_FALL
                if step < TEAR_LAST_STEP:
                    stamp(
                        canvas,
                        x=16 + side * TEAR_SIDE_DISTANCE + side * (step > TEAR_WIDEN_AFTER_STEP),
                        y=y,
                        rows=TEAR_DROP if step % 2 else TEAR_PAIR,
                    )

    return overlay


def sad() -> Animation:
    """Return the sad emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                openness=0.75,
                slant=-0.9,
                squash=SAD_SQUASH[index],
                tuft_offset_y=3.0,
                state=SAD_STATE[index],
                ghost_offset_x=SAD_GHOST_OFFSET_X,
                ghost_offset_y=1 + (index % 4 == SAD_GHOST_BOB_PHASE),
                orbit=spin(index=index, count=FRAME_COUNT, offset=SAD_ORBIT_START_DEGREES),
                orbit_radius=SAD_ORBIT_RADIUS,
                trail=False,
                look_offset_y=1,
                sway=SAD_SWAY[index] * 0.5,
                tail_swing=-1,
            ),
            tear_overlay(index),
        )
        for index in range(FRAME_COUNT)
    ]
    return ('emote_sad', 0.25, frames)


def steam_overlay(index: int) -> Overlay:
    """Return the overlay of anger marks and steam for one angry frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        stamp(
            canvas,
            x=ANGER_X,
            y=ANGER_Y,
            rows=ANGER if index % 2 == 0 else ANGER_ALTERNATE,
        )
        for side in (-1, 1):
            phase = (index + (0 if side < 0 else 4)) % STEAM_PHASES
            if phase < STEAM_VISIBLE_PHASES:
                stamp(
                    canvas,
                    x=16 + side * STEAM_SIDE_DISTANCE,
                    y=STEAM_TOP - phase * STEAM_RISE,
                    rows=STEAM if phase < STEAM_FULL_PHASES else STEAM_SMALL,
                )

    return overlay


def angry() -> Animation:
    """Return the angry emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        shake = ANGRY_SHAKE[index]
        frames.append(
            draw_qubit(
                Pose(
                    slant=1.0,
                    openness=0.8,
                    body_offset_x=shake,
                    state=1.0,
                    ghost_offset_x=5 - shake * 2,
                    ghost_offset_y=-1 - (index % 2),
                    tuft_spread=1.0,
                    tuft_offset_y=-1.0,
                    squash=0.97 + 0.03 * (index % 2),
                    beak_open=1 if index in ANGRY_BEAK_FRAMES else 0,
                    orbit=spin(index=index, count=FRAME_COUNT, offset=0),
                    orbit_radius=ANGRY_ORBIT_RADIUS,
                    sway=shake * 0.6,
                    tail_swing=shake * 2,
                    look_offset_y=1,
                ),
                steam_overlay(index),
            )
        )
    return ('emote_angry', 0.15, frames)


def zed_overlay(index: int) -> Overlay:
    """Return the overlay of drifting Zs for one sleepy frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for mark in range(ZED_MARKS):
            phase = (index + mark * 4) % ZED_PHASES
            x = ZED_LEFT + phase * ZED_DRIFT + mark * 2
            y = ZED_TOP - phase * ZED_RISE
            if y > -1:
                stamp(canvas, x=x, y=y, rows=ZED if phase < ZED_FULL_PHASES else ZED_SMALL)

    return overlay


def sleepy() -> Animation:
    """Return the sleepy emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                eye_style='normal' if index in DROWSY_FRAMES else 'closed',
                openness=0.3,
                squash=SLEEPY_SQUASH[index],
                tuft_offset_y=3.0,
                sway=SLEEPY_SWAY[index],
                state=SLEEPY_STATE[index],
                ghost_offset_x=2.0,
                ghost_offset_y=1,
                orbit=spin(index=index, count=FRAME_COUNT, offset=SLEEPY_ORBIT_START_DEGREES),
                orbit_radius=SLEEPY_ORBIT_RADIUS,
                trail=False,
                tail_swing=0,
                shadow=1.0,
            ),
            zed_overlay(index),
        )
        for index in range(FRAME_COUNT)
    ]
    return ('emote_sleepy', 0.3, frames)


def dots_overlay(lit: int) -> Overlay:
    """Return the overlay of three dots, the ``lit`` one (or all) bright.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        for dot in range(DOTS):
            glyph = 'm' if lit in {ALL_LIT, dot} else 'Q'
            x = DOTS_LEFT + dot * DOTS_SPACING
            for row in (DOTS_ROW, DOTS_ROW + 1):
                canvas.set(x=x, y=row, glyph=glyph)
                canvas.set(x=x + 1, y=row, glyph=glyph)

    return overlay


def thinking() -> Animation:
    """Return the thinking emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames = [
        draw_qubit(
            Pose(
                look_offset_x=1,
                look_offset_y=-1,
                sway=1.0,
                ghost_offset_x=THINKING_GHOST_OFFSET_X[index],
                state=THINKING_STATE[index],
                orbit=spin(index=index, count=FRAME_COUNT, offset=0),
                orbit_radius=11.0,
                tuft_offset_y=THINKING_TUFT[index],
                tuft_spread=0.4,
                openness_far=0.6,
                ring_color='C',
                body_offset_y=0,
            ),
            # 0..2 dots lit in turn, 3 all lit
            dots_overlay((index // 2) % 4),
        )
        for index in range(FRAME_COUNT)
    ]
    return ('emote_thinking', 0.16, frames)


def bulb_overlay(index: int) -> Overlay:
    """Return the overlay of the light bulb, its rays and its glow for one idea frame.

    Returns:
        A function drawing on the canvas.

    """

    def overlay(canvas: Canvas) -> None:
        if index >= BULB_FIRST_FRAME:
            bulb = BULB if index >= BULB_FULL_FRAME else BULB_SMALL
            stamp(
                canvas,
                x=BULB_X,
                y=BULB_FULL_Y if index >= BULB_FULL_FRAME else BULB_SMALL_Y,
                rows=bulb,
            )
        if index >= RAYS_FIRST_FRAME:
            for ray_x, ray_y in RAY_SPOTS:
                if (index + ray_x) % 2 == 0:
                    stamp(canvas, x=ray_x, y=ray_y, rows=SPARK_DOT)
        if index in IDEA_GLOW_FRAMES:
            for glow_x, glow_y in GLOW_SPOTS:
                stamp(canvas, x=glow_x, y=glow_y, rows=IDEA_SPARK)

    return overlay


def idea() -> Animation:
    """Return the idea emote.

    Returns:
        ``(namespace, frame interval, frames)``.

    """
    frames: list[Frame] = []
    for index in range(FRAME_COUNT):
        hop = IDEA_HOP[index]
        frames.append(
            draw_qubit(
                Pose(
                    body_offset_y=hop,
                    openness=1.0,
                    beak_open=1 if index in IDEA_PEAK_FRAMES else 0,
                    state=IDEA_STATE[index],
                    ghost_offset_x=IDEA_GHOST_OFFSET_X[index],
                    ghost_offset_y=-1,
                    orbit=spin(index=index, count=FRAME_COUNT, offset=0),
                    orbit_radius=IDEA_ORBIT_RADIUS,
                    tuft_offset_y=1.0 if index in IDEA_PEAK_FRAMES else 0.0,
                    tuft_spread=1.0 if index in IDEA_PEAK_FRAMES else 0.0,
                    shadow=1.0 + 0.05 * hop,
                    look_offset_x=1,
                    look_offset_y=-1 if index < IDEA_LOOK_UP_BEFORE else 0,
                ),
                bulb_overlay(index),
            )
        )
    return ('emote_idea', 0.18, frames)


def animations() -> list[Animation]:
    """Return the five emotes of this module.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [sad(), angry(), sleepy(), thinking(), idea()]
