"""emotes_b for Grimwire: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer (direction 's').  New colors use only this module's reserved glyphs
(j J l L m M n N); see MODEL.md.
"""

from owl import (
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
    draw_rune,
    draw_shadow,
    draw_tail,
    draw_wings_folded,
    finish,
    new_canvas,
    rune_ring_positions,
)

PALETTE_EXTENSION = {
    'j': (214, 56, 48),  # anger red
    'J': (130, 26, 36),  # anger red, dark
    'l': (255, 226, 90),  # lightbulb glow, yellow
    'L': (255, 247, 200),  # lightbulb glow, hot center
}


def stamp(canvas, left, top, rows, *, solid_only=False):
    """Put a small glyph picture on the effects layer ('.' leaves the cell alone)."""
    for dy, row in enumerate(rows):
        for dx, glyph in enumerate(row):
            if glyph != '.':
                canvas.put(left + dx, top + dy, glyph, layer='effects')


def compose(
    pose,
    *,
    openness=4,
    brightness=2,
    rune_intensity=2,
    halo=1,
    slant=1,
    brows=(0, 0),
    beak_open=0,
    glow_cells=None,
    glance=0,
    shadow_radius=10.0,
    effects=None,
):
    """draw_owl with a brow slant, a shadow size and an effects callback (symbols over the owl)."""
    canvas = new_canvas(pose.direction)
    draw_shadow(canvas, radius_x=shadow_radius)
    draw_tail(canvas, pose)
    draw_body(canvas, pose)
    draw_chest(canvas, pose)
    draw_rune(canvas, pose, intensity=rune_intensity, glow_cells=glow_cells)
    draw_back_gem(canvas, pose, intensity=rune_intensity)
    draw_feet(canvas, pose)
    draw_wings_folded(canvas, pose)
    draw_head(canvas, pose)
    draw_eyes(canvas, pose, openness=openness, brightness=brightness, glance=glance)
    draw_brows(canvas, pose, left_raise=brows[0], right_raise=brows[1], slant=slant)
    draw_beak(canvas, pose, open_pixels=beak_open)
    draw_ear_tufts(canvas, pose)
    if effects:
        effects(canvas)
    return finish(canvas, halo=halo)


# ---------------------------------------------------------------- sad

TEAR_DROP = ['cC', 'cc']
SPLASH = ['c..c', '.cc.']


def sad_animation():
    # Head sags, eyes dim and half lidded, brows steeply worried, a tear runs down each cheek.
    head_dy = [1, 1, 2, 2, 2, 1, 1, 1]
    openness = [3, 2, 2, 2, 3, 2, 2, 2]
    left_cheek_x, right_cheek_x = 7, 23
    frames = []
    for index in range(8):

        def effects(canvas, index=index):
            for cheek_x, phase in ((left_cheek_x, index), (right_cheek_x, (index + 4) % 8)):
                drop_y = 17 + phase * 1.3
                drop_y = int(round(drop_y))
                for trail_y in range(17, drop_y):  # the wet trail left behind
                    canvas.put(
                        cheek_x, trail_y, 'e' if trail_y == drop_y - 1 else 'd', layer='effects'
                    )
                stamp(canvas, cheek_x, drop_y, TEAR_DROP)
                if phase == 7:
                    stamp(canvas, cheek_x - 1, 28, SPLASH)

        pose = Pose(direction='s', head_dy=head_dy[index], tuft_wiggle=0)
        frames.append(
            compose(
                pose,
                openness=openness[index],
                brightness=1,
                rune_intensity=0 if index % 4 < 2 else 1,
                halo=0,
                slant=-2,
                brows=(0, 0),
                effects=effects,
            )
        )
    return ('emote_sad', 0.25, frames)


# ---------------------------------------------------------------- angry

STEAM_PUFF_LARGE = ['.hHh.', 'hHHHh', 'hHHhP', '.PPP.']
STEAM_PUFF_SMALL = ['.hh.', 'hHhP', '.PP.']
VEIN_BIG = ['jj.jj', 'jJ.Jj', '.....', 'jJ.Jj', 'jj.jj']
VEIN_SMALL = ['j.j', '.J.', 'j.j']


def angry_animation():
    # Brows slam down over narrowed blazing eyes, the head shakes, steam puffs from both sides.
    head_dx = [0, -1, 0, 1, 0, -1, 0, 1]
    wiggle = [0, 1, 0, 1, 0, 1, 0, 1]
    beak_open = [0, 0, 1, 1, 0, 0, 1, 1]
    brow_drop = [-1, -1, -1, -1, -1, -1, -1, -1]
    frames = []
    for index in range(8):

        def effects(canvas, index=index):
            rise = index % 4  # two puff cycles per loop, each puff rises as it fades
            left_x, right_x = 0, 27
            if rise < 2:
                stamp(canvas, left_x, 12 - rise * 3, STEAM_PUFF_LARGE)
                stamp(canvas, right_x, 12 - rise * 3, STEAM_PUFF_LARGE)
            else:
                stamp(canvas, left_x + 1, 5 - (rise - 2) * 2, STEAM_PUFF_SMALL)
                stamp(canvas, right_x + 1, 5 - (rise - 2) * 2, STEAM_PUFF_SMALL)
            if index % 2:
                stamp(canvas, 14, 3, VEIN_BIG)
            else:
                stamp(canvas, 15, 4, VEIN_SMALL)

        pose = Pose(direction='s', head_dx=head_dx[index], head_dy=0, tuft_wiggle=wiggle[index])
        frames.append(
            compose(
                pose,
                openness=3,
                brightness=3,
                rune_intensity=3,
                halo=2,
                slant=2,
                brows=(brow_drop[index], brow_drop[index]),
                beak_open=beak_open[index],
                effects=effects,
            )
        )
    return ('emote_angry', 0.15, frames)


# ---------------------------------------------------------------- sleepy

Z_SMALL = ['eee', '.e.', 'eee']
Z_MEDIUM = ['cccc', '..c.', '.c..', 'cccc']
Z_LARGE = ['ccccc', '...c.', '..c..', '.c...', 'ccccc']


def sleepy_animation():
    # Lids sink and spring back as the head nods, the rune dims, Zs drift up and grow.
    openness = [3, 2, 2, 1, 1, 0, 1, 2]
    head_dy = [0, 0, 1, 2, 2, 2, 1, 0]
    rune = [1, 1, 1, 0, 0, 0, 1, 1]
    frames = []
    for index in range(8):

        def effects(canvas, index=index):
            for offset in (0, 4):  # two Zs, half a loop apart
                life = ((index + offset) % 8) / 8.0
                rise_y = int(round(13 - life * 11))
                if life < 0.4:
                    stamp(canvas, 28, rise_y, Z_SMALL)
                elif life < 0.7:
                    stamp(canvas, 27, rise_y, Z_MEDIUM)
                else:
                    stamp(canvas, 27, max(rise_y, 1), Z_LARGE)

        pose = Pose(direction='s', head_dy=head_dy[index], tuft_wiggle=0)
        frames.append(
            compose(
                pose,
                openness=openness[index],
                brightness=1 if openness[index] else 0,
                rune_intensity=rune[index],
                halo=1 if rune[index] else 0,
                slant=0,
                effects=effects,
            )
        )
    return ('emote_sleepy', 0.3, frames)


# ---------------------------------------------------------------- thinking


def thinking_animation():
    # The AI loading animation: a light chases around the rune ring while the eyes scan and
    # three dots fill in beside the head.
    ring = rune_ring_positions(Pose(direction='s'))
    ring_length = len(ring)
    trail = ['C', 'C', 'c', 'c', 'c', 'e', 'e', 'd', 'd']
    glance = [-1, -1, 0, 1, 1, 1, 0, -1]
    head_dx = [0, 0, 0, 1, 1, 1, 0, 0]
    dot_count = [1, 2, 3, 3, 1, 2, 3, 3]
    frames = []
    for index in range(8):
        head_position = (index * ring_length) // 4  # two laps per loop
        glow_cells = dict.fromkeys(ring, 'D')
        for offset, glyph in enumerate(trail):
            glow_cells[ring[(head_position - offset) % ring_length]] = glyph

        def effects(canvas, index=index):
            # a thought trail growing up and out of the head: three bubbles light in turn
            newest = dot_count[index] - 1
            stamp(canvas, 27, 11, ['C' if newest == 0 else 'c'])
            if newest >= 1:
                stamp(canvas, 28, 8, ['cc', 'cc'] if newest == 1 else ['cC', 'cc'])
            if newest >= 2:
                stamp(canvas, 28, 3, ['.cc.', 'cCCc', 'cCCc', '.cc.'])

        pose = Pose(
            direction='s',
            head_dx=head_dx[index],
            head_dy=0,
            tuft_wiggle=1 if index % 4 in (1, 2) else 0,
        )
        frames.append(
            compose(
                pose,
                openness=4 if index % 4 != 3 else 3,
                brightness=3,
                rune_intensity=2,
                halo=1,
                slant=0,
                brows=(0, 2),
                glow_cells=glow_cells,
                glance=glance[index],
                effects=effects,
            )
        )
    return ('emote_thinking', 0.2, frames)


# ---------------------------------------------------------------- idea

BULB_OFF = ['.PPP.', 'PpppP', 'PpppP', 'PpppP', '.PpP.', '.yYy.', '..y..']
BULB_DIM = ['.lll.', 'lYYYl', 'lY.Yl', 'lYYYl', '.lll.', '.yYy.', '..y..']
BULB_ON = ['.lll.', 'lLLLl', 'lLLLl', 'lLLLl', '.lLl.', '.yYy.', '..y..']
RAYS_SMALL = [(29, 1), (27, 2), (31, 2)]
RAYS_LARGE = [(29, 0), (29, 1), (27, 2), (26, 1), (31, 2), (31, 1), (31, 5), (31, 7)]


def idea_animation():
    # A bulb blinks on over the head: wide eyes, raised brows, a hop, then a settled grin of rays.
    bulb = [None, BULB_OFF, BULB_DIM, BULB_OFF, BULB_ON, BULB_ON, BULB_ON, BULB_ON]
    rays = [(), (), (), (), RAYS_SMALL, RAYS_LARGE, RAYS_LARGE, RAYS_SMALL]
    body_dy = [0, 0, 0, 0, -1, 0, -1, 0]
    raise_by = [0, 1, 1, 1, 2, 2, 2, 1]
    beak_open = [0, 0, 0, 0, 1, 1, 1, 0]
    glance = [0, 0, 0, 0, 0, 0, 0, 0]
    frames = []
    for index in range(8):

        def effects(canvas, index=index):
            if bulb[index]:
                stamp(canvas, 27, 3, bulb[index])
            for ray_x, ray_y in rays[index]:
                canvas.put(ray_x, ray_y, 'l', layer='effects')

        pose = Pose(
            direction='s', body_dy=body_dy[index], head_dy=0, tuft_wiggle=1 if index >= 4 else 0
        )
        frames.append(
            compose(
                pose,
                openness=4,
                brightness=3 if index >= 1 else 2,
                rune_intensity=3 if index >= 4 else 2,
                halo=2 if index >= 4 else 1,
                slant=-1 if 1 <= index < 4 else 0 if index < 8 else 1,
                brows=(raise_by[index], raise_by[index]),
                beak_open=beak_open[index],
                glance=glance[index],
                shadow_radius=10.0 - 2.0 * (body_dy[index] < 0),
                effects=effects,
            )
        )
    return ('emote_idea', 0.18, frames)


def animations():
    return [
        sad_animation(),
        angry_animation(),
        sleepy_animation(),
        thinking_animation(),
        idea_animation(),
    ]
