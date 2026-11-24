"""emote_sad, emote_angry, emote_sleepy, emote_thinking (the AI loading animation), emote_idea."""

from parts import BULB_OFF, BULB_ON, LARGE_Z, PUFF, SMALL_Z, VEIN, Pose, draw_ohm, put, stamp


def build(count, make):
    frames = []
    for index in range(count):
        pose, extras = make(index)
        frames.append(draw_ohm(pose, extras))
    return frames


def sad():
    drop = [0, 1, 2, 3, 4, 0, 1, 2]
    squash = [0.95, 0.95, 0.94, 0.94, 0.94, 0.95, 0.95, 0.94]

    def make(index):
        def extras(canvas, frame):
            for side in (-1, 1):
                x = frame.center_x + side * 4.3 + (0.5 if side > 0 else -0.5)
                if drop[index] > 0:
                    put(canvas, x, 17 + drop[index] * 1.6, 'm')
                    put(canvas, x, 18 + drop[index] * 1.6, 'M')
                put(canvas, x, 16 + min(drop[index], 2) * 0.5, 'm')

        return Pose(
            slant=-0.9,
            openness=0.5,
            look_dy=1,
            squash=squash[index],
            halo_glow=1,
            gem=[1, 1, 0, 0, 0, 1, 1, 0][index],
            halo_dy=1,
            body_dy=0,
        ), extras

    return build(8, make)


def angry():
    shake = [0, 1, 0, -1, 0, 1, 0, -1]
    steam = [0, 1, 2, 3, 0, 1, 2, 3]

    def make(index):
        def extras(canvas, frame):
            for side, offset in ((-1, 0), (1, 2)):
                rise = (steam[index] + offset) % 4
                if rise < 3:
                    stamp(canvas, 2 if side < 0 else 26, 10 - rise * 2, PUFF, {})
            if index % 2 == 0:
                stamp(canvas, 24, 3, VEIN, {})

        return Pose(
            slant=1.0,
            openness=0.55,
            body_dx=shake[index] * (1 if index in (1, 3, 5, 7) else 0),
            squash=0.97 if index % 2 else 1.0,
            halo_glow=2 if index % 2 else 3,
            gem=3,
            gem_tint='red',
            band_lit=-1,
            look_dy=1,
        ), extras

    return build(8, make)


def sleepy():
    openness = [0.4, 0.3, 0.2, 0.1, 0.0, 0.0, 0.1, 0.3]
    nod = [0, 0, 1, 1, 1, 1, 0, 0]
    squash = [1.0, 1.02, 1.03, 1.03, 1.02, 1.0, 0.98, 0.98]

    def make(index):
        def extras(canvas, frame):
            phase = index
            stamp(
                canvas,
                22 + (phase % 4),
                8 - phase % 4 * 1,
                SMALL_Z if phase % 8 < 4 else LARGE_Z,
                {},
            )
            if phase >= 4:
                stamp(canvas, 24, max(2, 5 - (phase - 4) * 1), SMALL_Z, {})

        closed = openness[index] == 0.0
        return Pose(
            openness=max(openness[index], 0.15),
            eye_style='closed' if closed else 'normal',
            look_dy=1,
            squash=squash[index],
            halo_glow=1,
            gem=[1, 1, 0, 0, 0, 0, 1, 1][index],
            body_dy=nod[index],
        ), extras

    return build(8, make)


def thinking():
    def make(index):
        def extras(canvas, frame):
            dots = index % 4
            for dot in range(dots):
                stamp(canvas, 22 + dot * 3, 3 if dot % 2 == 0 else 4, ['CC', 'CC'], {})

        return Pose(
            openness=0.7,
            look_dx=1,
            look_dy=-1,
            halo_comet=-128 + index * 32,
            band_lit=index % 4 - 0 if index % 4 < 3 else -1,
            halo_glow=2,
            gem=2,
            halo_dx=0,
        ), extras

    return build(8, make)


def idea():
    hop = [0, 0, -1, -3, -2, -1, 0, 0]
    bulb_lit = [False, False, False, True, True, True, True, True]

    def make(index):
        def extras(canvas, frame):
            if index >= 1:
                stamp(
                    canvas,
                    25,
                    3 + (1 if index == 1 else 0),
                    BULB_ON if bulb_lit[index] else BULB_OFF,
                    {},
                )
            if bulb_lit[index] and index in (3, 4):
                for x, y in ((24, 2), (29, 2), (23, 6), (29, 7)):
                    put(canvas, x, y, 'Y')

        return Pose(
            openness=0.95 if index >= 3 else 0.7,
            look_dy=-1,
            body_dy=hop[index],
            legs='dangle' if hop[index] < -2 else 'stand',
            halo_dy=-1 if hop[index] < -2 else 0,
            halo_glow=3 if index >= 3 else 2,
            gem=3 if index >= 3 else 2,
            band_glow=1 if index in (3, 4) else 0,
            left_lift=1 if hop[index] else 0,
            right_lift=1 if hop[index] else 0,
        ), extras

    return build(8, make)


def animations():
    return [
        ('emote_sad', 0.25, sad()),
        ('emote_angry', 0.15, angry()),
        ('emote_sleepy', 0.3, sleepy()),
        ('emote_thinking', 0.2, thinking()),
        ('emote_idea', 0.18, idea()),
    ]
