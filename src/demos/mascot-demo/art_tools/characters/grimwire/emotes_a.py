"""Grimwire emotes, set A: emote_happy, emote_laugh, emote_love, emote_surprised, emote_confused.

All five face the viewer (view 's').  Frames are built from the owl.py parts with the standard layer
order; expression changes come from custom lens interiors (arcs, hearts, wide eyes), raised brows,
an opening beak, a bobbing body and effects-layer symbols (sparkles, hearts, a "!" and a "?").

New colors (reserved glyphs for emotes_a): pink for love.
"""

import math

from owl import (
    Pose,
    draw_beak,
    draw_body,
    draw_brows,
    draw_chest,
    draw_ear_tufts,
    draw_feet,
    draw_head,
    draw_lens,
    draw_rune,
    draw_shadow,
    draw_tail,
    draw_wings_folded,
    draw_wings_spread,
    finish,
    geometry,
    lens_layout,
    new_canvas,
    rune_projection,
    rune_ring_positions,
)

PALETTE_EXTENSION = {
    '8': (255, 111, 168),  # pink
    '9': (184, 46, 104),  # deep pink
    'f': (255, 194, 218),  # light pink
}

# ---------------------------------------------------------------- lens interiors (5x5, '.' = dark socket)

ARC_HAPPY = ['.....', '..C..', '.CcC.', 'Cc.cC', '.....']  # a joyful ^, two pixels thick
LAUGH_LEFT = ['.cc..', '..cc.', '...Cc', '..cc.', '.cc..']  # a squeezed '>'
LAUGH_RIGHT = ['..cc.', '.cc..', 'cC...', '.cc..', '..cc.']  # a squeezed '<'
HEART_EYE = ['.8.8.', '8f888', '88888', '.898.', '..9..']
WIDE_EYE = ['.CCC.', 'CCCCC', 'CCDDC', 'CCDDC', '.CCC.']  # surprise: big white, small pupil
SPIRAL = ['.ccc.', 'c...c', 'c.C.c', 'c.ccc', '.cc..']


def rotate(pattern):
    """Quarter turn clockwise (the dizzy spiral)."""
    return [''.join(pattern[4 - column][row] for column in range(5)) for row in range(5)]


# ---------------------------------------------------------------- effects-layer symbols

HEART_BIG = ['.8.8.', '8f888', '88888', '.898.', '..9..']
HEART_SMALL = ['8.8', '888', '.9.']
SPARKLE_SMALL = ['.C.', 'CkC', '.C.']
SPARKLE_TINY = ['k']
EXCLAMATION = ['YY', 'YY', 'YY', 'Yy', '..', 'YY', 'Yy']
QUESTION = ['.YYY.', 'YY.YY', '...YY', '..YY.', '..Y..', '.....', '..Y..']
DROPLET = ['Cc', 'cc']


def stamp(canvas, left, top, rows, outline=True):
    """Draw a small symbol on the effects layer (screen coordinates in the south view)."""
    cells = {
        (left + column, top + row): glyph
        for row, text in enumerate(rows)
        for column, glyph in enumerate(text)
        if glyph != '.'
    }
    if outline:
        for x, y in cells:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if (x + dx, y + dy) not in cells and canvas.get(
                        x + dx, y + dy, 'effects'
                    ) is None:
                        canvas.put(x + dx, y + dy, 'o', 'effects')
    for (x, y), glyph in cells.items():
        canvas.put(x, y, glyph, 'effects')


def rune_glow(pose, glyph_ring, glyph_core):
    """Recolor the rune ring and core (pink for love)."""
    center_x, center_y, _ = rune_projection(pose)
    cells = dict.fromkeys(rune_ring_positions(pose), glyph_ring)
    for y in range(32):
        for x in range(32):
            if math.hypot(x - center_x, y - center_y) <= 1.1:
                cells[x, y] = glyph_core
    return cells


# ---------------------------------------------------------------- frame renderer


def draw_lens_pattern(canvas, center_x, center_y, pattern, *, half_width=3.5):
    """Replace a lens interior with a 5x5 pattern.  Cells outside the socket are left alone."""
    inner = half_width - 1.0
    for row, text in enumerate(pattern):
        for column, glyph in enumerate(text):
            x = int(center_x) - 2 + column
            y = int(center_y) - 2 + row
            if ((x - center_x) / inner) ** 2 + ((y - center_y) / 2.5) ** 2 <= 1.0:
                canvas.put(x, y, 'D' if glyph == '.' else glyph)


def draw_eyes_custom(canvas, pose, specs):
    """Spectacles with per-lens content: a dict of draw_lens arguments or a 5x5 pattern."""
    layout = lens_layout(pose)
    geo = geometry(pose)
    cy = geo['head_cy'] + 1.5
    first, second = layout
    for x in range(int(first[0] + first[2]) + 1, int(second[0] - second[2]) + 1):
        canvas.put(x, int(cy) - 1, 'Y')  # the bridge
    for (lens_x, lens_y, half_width), spec in zip(layout, specs, strict=True):
        if isinstance(spec, dict):
            draw_lens(canvas, lens_x, lens_y, half_width, **spec)
        else:
            draw_lens(canvas, lens_x, lens_y, half_width, openness=4, brightness=2)
            draw_lens_pattern(canvas, lens_x, lens_y, spec, half_width=half_width)


def render(
    *,
    body_dy=0,
    head_dx=0,
    head_dy=0,
    wiggle=0,
    eyes=None,
    rune=2,
    glow_cells=None,
    brows=(0, 0),
    slant=1,
    beak_open=0,
    wings='folded',
    flap=0.0,
    shadow_radius=10.0,
    extras=(),
    halo=1,
    blush=False,
    brow_gap=True,
):
    """One south-facing frame.  eyes: pair of lens specs (default: normal open eyes)."""
    pose = Pose(
        direction='s',
        body_dy=body_dy,
        head_dx=head_dx,
        head_dy=head_dy,
        tuft_wiggle=wiggle,
        left_foot_lift=max(0, -body_dy),
        right_foot_lift=max(0, -body_dy),
    )
    canvas = new_canvas('s')
    draw_shadow(canvas, radius_x=shadow_radius)
    draw_tail(canvas, pose)
    draw_body(canvas, pose)
    draw_chest(canvas, pose)
    draw_rune(
        canvas,
        pose,
        intensity=rune,
        glow_cells=glow_cells(pose) if callable(glow_cells) else glow_cells,
    )
    draw_feet(canvas, pose)
    if wings == 'folded':
        draw_wings_folded(canvas, pose)
    else:
        draw_wings_spread(canvas, pose, flap=flap)
    draw_head(canvas, pose)
    draw_eyes_custom(canvas, pose, eyes or ({}, {}))
    before_brows = [row[:] for row in canvas.layers['body']]
    draw_brows(canvas, pose, left_raise=brows[0], right_raise=brows[1], slant=slant)
    if brow_gap:  # keep the two brows apart: no unibrow when they are level or raised
        for y in range(32):
            for x in (15, 16):
                canvas.layers['body'][y][x] = before_brows[y][x]
    if blush:  # rosy cheeks on the parchment face disc
        blush_y = int(geometry(pose)['head_cy'] + 1.5) + 4
        for x in (9, 10, 21, 22):
            canvas.put(x + head_dx, blush_y, '8')
    draw_beak(canvas, pose, open_pixels=beak_open)
    draw_ear_tufts(canvas, pose)
    for extra in extras:
        extra(canvas)
    return finish(canvas, halo=halo)


def at(function, *arguments):
    """Bind an effects function to its arguments (applied once the canvas exists)."""
    return lambda canvas: function(canvas, *arguments)


# ---------------------------------------------------------------- the five emotes


def emote_happy():
    """A delighted hop: crouch, spring up with a chirp and sparkles, land, settle.  6 frames."""
    body = [1, -1, -2, -1, 0, 0]
    sparkles = [
        [],
        [at(stamp, 2, 6, SPARKLE_SMALL, False)],
        [at(stamp, 2, 4, SPARKLE_SMALL, False), at(stamp, 28, 11, SPARKLE_SMALL, False)],
        [at(stamp, 27, 5, SPARKLE_SMALL, False), at(stamp, 3, 9, SPARKLE_TINY, False)],
        [at(stamp, 28, 3, SPARKLE_TINY, False)],
        [],
    ]
    frames = []
    for index in range(6):
        frames.append(
            render(
                body_dy=body[index],
                head_dy=0,
                wiggle=index % 2,
                eyes=(ARC_HAPPY, ARC_HAPPY),
                wings='spread' if index == 2 else 'folded',
                flap=0.6,
                rune=3 if index in (2, 3) else 2,
                brows=(1, 1) if index else (0, 0),
                slant=0,
                beak_open=1 if index in (1, 2, 3) else 0,
                shadow_radius=10.0 + 0.7 * min(body[index], 0),
                extras=sparkles[index],
                blush=index in (2, 3, 4),
            )
        )
    return ('emote_happy', 0.15, frames)


def emote_laugh():
    """Shaking with laughter: squeezed '> <' eyes, head thrown back, beak gaping, tears flung out.  8 frames."""
    shake = [-1, 1, -1, 1, -1, 1, -1, 1]
    bounce = [0, -1, 0, -1, 0, -1, 0, -1]
    left_path = [(5, 12), (3, 10), (1, 9)]
    right_path = [(25, 12), (27, 10), (29, 9)]
    frames = []
    for index in range(8):
        extras = []
        left_step = index % 4
        right_step = (index + 2) % 4
        if left_step < 3:
            extras.append(at(stamp, *left_path[left_step], DROPLET, False))
        if right_step < 3:
            extras.append(at(stamp, *right_path[right_step], DROPLET, False))
        side = 2 if index % 2 else 29  # shake marks beside the body
        extras.append(at(stamp, side, 17, ['k', 'k', 'k'], False))
        frames.append(
            render(
                body_dy=bounce[index],
                head_dx=shake[index],
                head_dy=-1 if index % 2 else 0,
                wiggle=index % 2,
                eyes=(LAUGH_LEFT, LAUGH_RIGHT),
                rune=3 if index % 2 else 2,
                brows=(2, 2),
                slant=0,
                beak_open=3 if index % 2 == 0 else 2,
                shadow_radius=10.0 + 0.7 * bounce[index],
                extras=extras,
                blush=True,
            )
        )
    return ('emote_laugh', 0.1, frames)


def emote_love():
    """Heart-eyed and swooning: pink hearts in the lenses, pink rune, blush, hearts drifting up.  8 frames."""
    sway = [0, 0, 1, 1, 0, 0, -1, -1]
    frames = []
    for index in range(8):
        beat = index % 4 in (1, 2)
        right_y = 14 - 2 * index
        left_y = 14 - 2 * ((index + 4) % 8)
        extras = [at(stamp, 27, right_y, HEART_BIG), at(stamp, 2, left_y, HEART_SMALL)]
        pulse = HEART_EYE if beat else [row.replace('f', '8') for row in HEART_EYE]
        frames.append(
            render(
                body_dy=-1 if beat else 0,
                head_dx=sway[index],
                head_dy=0,
                wiggle=index % 2,
                eyes=(pulse, pulse),
                rune=3 if beat else 2,
                glow_cells=lambda pose, beat=beat: rune_glow(
                    pose, '8' if not beat else 'f', 'f' if beat else '8'
                ),
                brows=(1, 1),
                slant=-1,
                shadow_radius=10.0 - 0.7 * beat,
                extras=extras,
                blush=True,
            )
        )
    return ('emote_love', 0.18, frames)


def emote_surprised():
    """A startled jump: eyes go wide, brows shoot up, beak gapes, a '!' pops up.  6 frames."""
    body = [0, -2, -2, -1, 0, 0]
    shown = [False, True, True, True, True, False]
    frames = []
    for index in range(6):
        wide = index in (1, 2, 3, 4)
        extras = []
        if shown[index]:
            extras.append(at(stamp, 27, 3 - (1 if index == 1 else 0), EXCLAMATION))
            if index in (1, 2):
                extras += [at(stamp, 1, 5, ['k.k', '.k.', 'k.k'], False)]
        frames.append(
            render(
                body_dy=body[index],
                head_dy=-1 if index in (1, 2) else 0,
                wiggle=1 if index in (1, 2) else 0,
                eyes=(WIDE_EYE, WIDE_EYE) if wide else ({'brightness': 3}, {'brightness': 3}),
                rune=3 if wide else 2,
                brows=(3, 3) if wide else (1, 1),
                slant=0 if wide else 1,
                beak_open=3 if wide else 0,
                shadow_radius=10.0 + 0.7 * min(body[index], 0),
                extras=extras,
            )
        )
    return ('emote_surprised', 0.14, frames)


def emote_confused():
    """Puzzled: head tilts, eyes wander, one brow cocked, then dizzy spirals; a '?' bobs.  8 frames."""
    tilt = [0, -1, -1, 0, 1, 1, 0, 0]
    glance = [0, -1, -1, 0, 1, 1, 0, 0]
    spiral = [
        None,
        None,
        None,
        SPIRAL,
        rotate(SPIRAL),
        rotate(rotate(SPIRAL)),
        rotate(rotate(rotate(SPIRAL))),
        None,
    ]
    frames = []
    for index in range(8):
        pattern = spiral[index]
        eyes = (
            (pattern, pattern)
            if pattern
            else (
                {'openness': 4, 'brightness': 2, 'glance': glance[index]},
                {'openness': 4 if index % 4 != 2 else 3, 'brightness': 2, 'glance': glance[index]},
            )
        )
        extras = [at(stamp, 27, 2 + (index % 2), QUESTION)]
        frames.append(
            render(
                body_dy=0,
                head_dx=tilt[index],
                head_dy=0,
                wiggle=index % 2,
                eyes=eyes,
                rune=2 if index % 2 else 1,
                brows=(3, 0),
                slant=1 if pattern is None else 0,
                brow_gap=False,
                beak_open=1 if index in (3, 6) else 0,
                extras=extras,
            )
        )
    return ('emote_confused', 0.2, frames)


def animations():
    return [emote_happy(), emote_laugh(), emote_love(), emote_surprised(), emote_confused()]
