"""emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea (all facing the viewer)."""

from parts import ANGER, BULB, STEAM, ZED, ZED_SMALL, Pose, draw_qubit, stamp


def spin(index, count, offset=0.0):
    return offset + 360.0 * index / count


def sad():
    count = 8
    frames = []
    for index in range(count):

        def overlay(canvas, index=index):
            for side in (-1, 1):
                for drop in range(2):
                    step = (index + drop * 4 + (2 if side > 0 else 0)) % 8
                    y = 16 + step * 1.3
                    if step < 7:
                        stamp(
                            canvas,
                            16 + side * 4.4 + side * (step > 4),
                            y,
                            ['q'] if step % 2 else ['q', 'Q'],
                            {},
                        )

        frames.append(
            draw_qubit(
                Pose(
                    openness=0.75,
                    slant=-0.9,
                    squash=[0.95, 0.94, 0.93, 0.94, 0.95, 0.96, 0.96, 0.95][index],
                    tuft_dy=3.0,
                    state=[0.0, 0.0, 0.0, 0.25, 0.0, 0.0, 0.0, 0.0][index],
                    ghost_dx=3.0,
                    ghost_dy=1 + (index % 4 == 2),
                    orbit=spin(index, count, 200),
                    orbit_radius=8.0,
                    trail=False,
                    look_dy=1,
                    sway=[0, 0.5, 1, 0.5, 0, -0.5, -1, -0.5][index] * 0.5,
                    tail_swing=-1,
                ),
                overlay,
            )
        )
    return ('emote_sad', 0.25, frames)


def angry():
    count = 8
    frames = []
    for index in range(count):
        shake = [0, 1, -1, 1, 0, -1, 1, -1][index]

        def overlay(canvas, index=index):
            stamp(canvas, 23, 3, ANGER if index % 2 == 0 else ['U.U', '.U.', 'U.U'], {})
            for side in (-1, 1):
                phase = (index + (0 if side < 0 else 4)) % 8
                if phase < 6:
                    stamp(
                        canvas,
                        16 + side * 9.5,
                        12 - phase * 1.2,
                        STEAM if phase < 3 else ['.q.'],
                        {},
                    )

        frames.append(
            draw_qubit(
                Pose(
                    slant=1.0,
                    openness=0.8,
                    body_dx=shake,
                    state=1.0,
                    ghost_dx=5 - shake * 2,
                    ghost_dy=-1 - (index % 2),
                    tuft_spread=1.0,
                    tuft_dy=-1.0,
                    squash=0.97 + 0.03 * (index % 2),
                    beak_open=1 if index in (2, 3, 6, 7) else 0,
                    orbit=spin(index, count, 0),
                    orbit_radius=10.0,
                    sway=shake * 0.6,
                    tail_swing=shake * 2,
                    look_dy=1,
                ),
                overlay,
            )
        )
    return ('emote_angry', 0.15, frames)


def sleepy():
    count = 8
    frames = []
    squash = [1.0, 1.01, 1.02, 1.03, 1.02, 1.01, 1.0, 0.99]
    for index in range(count):

        def overlay(canvas, index=index):
            for mark in range(2):
                phase = (index + mark * 4) % 8
                x = 22 + phase * 0.5 + mark * 2
                y = 9 - phase * 1.1
                if y > -1:
                    stamp(canvas, x, y, ZED if phase < 4 else ZED_SMALL, {})

        drowsy = index in (3, 4)
        frames.append(
            draw_qubit(
                Pose(
                    eye_style='normal' if drowsy else 'closed',
                    openness=0.3,
                    squash=squash[index],
                    tuft_dy=3.0,
                    sway=[0, 0.5, 1, 1.5, 1, 0.5, 0, 0][index],
                    state=[0.0, 0.0, 0.0, 0.0, 0.25, 0.5, 0.25, 0.0][index],
                    ghost_dx=2.0,
                    ghost_dy=1,
                    orbit=spin(index, count, 90),
                    orbit_radius=9.0,
                    trail=False,
                    tail_swing=0,
                    shadow=1.0,
                ),
                overlay,
            )
        )
    return ('emote_sleepy', 0.3, frames)


def thinking():
    count = 8
    frames = []
    for index in range(count):
        lit = (index // 2) % 4  # 0..2 dots lit in turn, 3 all lit: a loading indicator

        def overlay(canvas, lit=lit, index=index):
            for dot in range(3):
                glyph = 'm' if (lit == 3 or dot == lit) else 'Q'
                x = 12 + dot * 4
                canvas[1][x] = glyph
                canvas[1][x + 1] = glyph
                canvas[2][x] = glyph
                canvas[2][x + 1] = glyph

        frames.append(
            draw_qubit(
                Pose(
                    look_dx=1,
                    look_dy=-1,
                    sway=1.0,
                    ghost_dx=[5, 4, 3, 4, 5, 4, 3, 4][index],
                    state=[0.0, 0.5, 1.0, 0.5, 0.0, 0.5, 1.0, 0.5][index],
                    orbit=spin(index, count, 0),
                    orbit_radius=11.0,
                    tuft_dy=[1, 0, 1, 0, 1, 0, 1, 0][index],
                    tuft_spread=0.4,
                    openness_far=0.6,
                    ring_color='C',
                    body_dy=0,
                ),
                overlay,
            )
        )
    return ('emote_thinking', 0.16, frames)


def idea():
    count = 8
    frames = []
    for index in range(count):

        def overlay(canvas, index=index):
            if index >= 2:
                bulb = BULB if index >= 3 else ['..v..', '.vVv.', '..v..']
                stamp(canvas, 22, 1 if index >= 3 else 3, bulb, {'Q': 'Q'})
            if index >= 4:
                for dx, dy in ((20, 3), (20, 8), (29, 2), (29, 8)):
                    if (index + dx) % 2 == 0:
                        stamp(canvas, dx, dy, ['V'], {})
            if index in (3, 4, 5):
                stamp(canvas, 18, 1, ['v'], {})
                stamp(canvas, 30, 5, ['v'], {})

        hop = [0, 0, -1, -2, -2, -1, 0, 0][index]
        frames.append(
            draw_qubit(
                Pose(
                    body_dy=hop,
                    openness=1.0,
                    beak_open=1 if index in (3, 4) else 0,
                    state=[0.0, 0.0, 0.5, 1.0, 0.5, 1.0, 0.5, 0.0][index],
                    ghost_dx=[5, 5, 4, 2, 0, 2, 4, 5][index],
                    ghost_dy=-1,
                    orbit=spin(index, count, 0),
                    orbit_radius=10.0,
                    tuft_dy=1.0 if index in (3, 4) else 0.0,
                    tuft_spread=1.0 if index in (3, 4) else 0.0,
                    shadow=1.0 + 0.05 * hop,
                    look_dx=1,
                    look_dy=-1 if index < 3 else 0,
                ),
                overlay,
            )
        )
    return ('emote_idea', 0.18, frames)


def animations():
    return [sad(), angry(), sleepy(), thinking(), idea()]
