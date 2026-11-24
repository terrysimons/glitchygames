"""emote_happy, emote_laugh, emote_love, emote_surprised, emote_confused (all facing the viewer)."""

from parts import BANG, HEART, QUESTION, SPARKLE, Pose, draw_ohm, put, stamp


def build(count, make):
    frames = []
    for index in range(count):
        pose, extras = make(index)
        frames.append(draw_ohm(pose, extras))
    return frames


def happy():
    hop = [0, -2, -3, -1, 0, 0]
    twinkle = [None, 0, 1, 2, 1, None]

    def make(index):
        def extras(canvas, frame):
            if twinkle[index] is not None:
                stamp(canvas, 24 + twinkle[index], 2 + twinkle[index], SPARKLE, {})

        return Pose(
            eye_style='happy',
            blush=1,
            body_dy=hop[index],
            halo_glow=[2, 3, 3, 3, 2, 2][index],
            gem=[2, 3, 3, 3, 2, 2][index],
            beak_open=1 if index in (2, 3) else 0,
            left_lift=1 if hop[index] else 0,
            right_lift=1 if hop[index] else 0,
            legs='dangle' if hop[index] < -2 else 'stand',
            halo_dy=-1 if hop[index] < -1 else 0,
            shadow=1.0 + 0.1 * hop[index],
        ), extras

    return build(6, make)


def laugh():
    bounce = [0, -1, 0, -2, 0, -1, 0, -2]
    squash = [1.0, 1.04, 0.96, 1.04, 0.96, 1.04, 0.96, 1.04]
    tears = [0, 1, 2, 3, 0, 1, 2, 3]

    def make(index):
        def extras(canvas, frame):
            for side in (-1, 1):
                for step in range(2):
                    x = 16 + side * 7.5 + side * step * 0.7
                    y = 14 + tears[index] * 1.2 + step * 3
                    if tears[index] or step == 0:
                        put(canvas, x, y, 'm')
                        put(canvas, x, y + 1, 'M')

        return Pose(
            eye_style='happy',
            blush=1,
            body_dy=bounce[index],
            squash=squash[index],
            beak_open=2 if index % 2 == 0 else 1,
            halo_glow=3 if index % 2 else 2,
            gem=3 if index % 2 else 2,
            halo_dy=-1 if bounce[index] < -1 else 0,
            left_lift=index % 2,
            right_lift=(index + 1) % 2,
        ), extras

    return build(8, make)


def love():
    def make(index):
        def extras(canvas, frame):
            rise = index % 8
            stamp(canvas, 23, 8 - rise if rise < 6 else 2, HEART if rise < 7 else [], {})
            stamp(canvas, 3, 6 - ((rise + 4) % 8) * 0.6, HEART if (rise + 4) % 8 < 6 else [], {})
            if index in (2, 3, 4):
                stamp(canvas, 12, 0, [], {})

        return Pose(
            eye_style='heart',
            blush=1,
            body_dy=[0, -1, 0, -1, 0, -1, 0, -1][index],
            squash=[1.0, 1.03, 1.0, 1.03, 1.0, 1.03, 1.0, 1.03][index],
            band_glow=1 if index % 2 else 0,
            halo_glow=[2, 3, 3, 2, 2, 3, 3, 2][index],
            gem=3,
        ), extras

    return build(8, make)


def surprised():
    jump = [0, -3, -4, -3, -1, 0]
    bang_visible = [False, True, True, True, True, True]

    def make(index):
        def extras(canvas, frame):
            if bang_visible[index]:
                stamp(canvas, 26, 3 + (1 if index > 3 else 0), BANG, {})
            if index in (1, 2):  # shock marks either side of the head
                for dx, dy in ((-9, -3), (-8, -1), (9, -3), (8, -1)):
                    put(
                        canvas,
                        frame.center_x + dx + (1 if dx > 0 else 0),
                        frame.center_y + dy - 1,
                        'Y',
                    )

        return Pose(
            openness=1.0,
            beak_open=2 if index in (1, 2) else 1 if index in (3, 4) else 0,
            body_dy=jump[index],
            legs='dangle' if jump[index] < -2 else 'stand',
            halo_dy=-1 if jump[index] < -2 else 0,
            halo_glow=3 if index in (1, 2, 3) else 2,
            gem=3,
            shadow=1.0 + 0.1 * jump[index],
            left_lift=1 if jump[index] else 0,
            right_lift=1 if jump[index] else 0,
        ), extras

    return build(6, make)


def confused():
    sway = [0, 1, 1, 0, -1, -1, 0, 0]
    look = [0, 1, 1, 0, -1, -1, 0, 0]
    bob = [0, 0, -1, -1, 0, 0, -1, 0]

    def make(index):
        def extras(canvas, frame):
            stamp(canvas, 25, 3 + bob[index] * -1, QUESTION, {})

        return Pose(
            body_dx=sway[index] * 0.0,
            halo_dx=sway[index],
            look_dx=look[index],
            look_dy=-1 if index in (2, 3) else 0,
            openness=0.75,
            slant=0.4 * (1 if index % 4 < 2 else -1),
            halo_glow=2,
            gem=[2, 3, 3, 2, 1, 1, 2, 2][index],
            body_dy=bob[index] if index in (2, 3) else 0,
        ), extras

    return build(8, make)


def animations():
    return [
        ('emote_happy', 0.15, happy()),
        ('emote_laugh', 0.1, laugh()),
        ('emote_love', 0.18, love()),
        ('emote_surprised', 0.14, surprised()),
        ('emote_confused', 0.2, confused()),
    ]
