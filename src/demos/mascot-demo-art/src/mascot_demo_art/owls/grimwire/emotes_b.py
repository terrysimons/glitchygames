"""emotes_b for Grimwire: emote_sad, emote_angry, emote_sleepy, emote_thinking, emote_idea.

All facing the viewer (direction 's').  New colors use only this module's reserved glyphs
(j J l L m M n N); see MODEL.md.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Final

from mascot_demo_art.owls.grimwire.owl import (
    Canvas,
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
    draw_rune,
    draw_shadow,
    draw_tail,
    draw_wings_folded,
    finish,
    new_canvas,
    rune_ring_positions,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from mascot_demo_art.owl_sprite import Animation

PALETTE_EXTENSION: Final = {
    'j': (214, 56, 48),  # anger red
    'J': (130, 26, 36),  # anger red, dark
    'l': (255, 226, 90),  # lightbulb glow, yellow
    'L': (255, 247, 200),  # lightbulb glow, hot center
}

FRAME_COUNT: Final = 8


def stamp(canvas: Canvas, *, left: int, top: int, rows: list[str]) -> None:
    """Put a small glyph picture on the effects layer ('.' leaves the cell alone)."""
    for offset_y, row in enumerate(rows):
        for offset_x, glyph in enumerate(row):
            if glyph != '.':
                canvas.put(x=left + offset_x, y=top + offset_y, glyph=glyph, layer='effects')


def compose(
    pose: Pose,
    look: Look,
    *,
    shadow_radius: float = 10.0,
    effects: Callable[[Canvas], None] | None = None,
) -> list[str]:
    """Draw the owl with a shadow size and an effects callback (symbols over the owl).

    Returns:
        The frame's rows of glyphs.

    """
    canvas = new_canvas(pose.direction)
    draw_shadow(canvas, radius_x=shadow_radius)
    draw_tail(canvas, pose)
    draw_body(canvas, pose)
    draw_chest(canvas, pose)
    draw_rune(canvas, pose, intensity=look.rune_intensity, glow_cells=look.glow_cells)
    draw_back_gem(canvas, pose, intensity=look.rune_intensity)
    draw_feet(canvas, pose)
    draw_wings_folded(canvas, pose)
    draw_head(canvas, pose)
    draw_eyes(canvas, pose, openness=look.openness, brightness=look.brightness, glance=look.glance)
    draw_brows(canvas, pose, left_raise=look.brows[0], right_raise=look.brows[1], slant=look.slant)
    draw_beak(canvas, pose, open_pixels=look.beak_open)
    draw_ear_tufts(canvas, pose)
    if effects:
        effects(canvas)
    return finish(canvas, halo=look.halo)


# ---------------------------------------------------------------- sad

TEAR_DROP: Final = ['cC', 'cc']
SPLASH: Final = ['c..c', '.cc.']
TEAR_TOP_ROW: Final = 17
TEAR_FALL_PER_PHASE: Final = 1.3
TEAR_SPLASH_PHASE: Final = 7  # the last phase of a tear's fall: it splashes at the feet
TEAR_SPLASH_ROW: Final = 28
LEFT_CHEEK_X: Final = 7
RIGHT_CHEEK_X: Final = 23
SAD_RUNE_PERIOD: Final = 4  # the rune dims for the first frames of every period...
SAD_RUNE_DIM_FRAMES: Final = 2  # ...this many of them


def _sad_effects(canvas: Canvas, *, index: int) -> None:
    """Draw a tear running down each cheek."""
    for cheek_x, phase in ((LEFT_CHEEK_X, index), (RIGHT_CHEEK_X, (index + 4) % FRAME_COUNT)):
        drop_y = round(TEAR_TOP_ROW + phase * TEAR_FALL_PER_PHASE)
        for trail_y in range(TEAR_TOP_ROW, drop_y):  # the wet trail left behind
            canvas.put(
                x=cheek_x, y=trail_y, glyph='e' if trail_y == drop_y - 1 else 'd', layer='effects'
            )
        stamp(canvas, left=cheek_x, top=drop_y, rows=TEAR_DROP)
        if phase == TEAR_SPLASH_PHASE:
            stamp(canvas, left=cheek_x - 1, top=TEAR_SPLASH_ROW, rows=SPLASH)


def sad_animation() -> Animation:
    """Head sags, eyes dim and half lidded, brows steeply worried, a tear runs down each cheek.

    Returns:
        The animation.

    """
    head_offset_y = [1, 1, 2, 2, 2, 1, 1, 1]
    openness = [3, 2, 2, 2, 3, 2, 2, 2]
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        pose = Pose(direction='s', head_offset_y=head_offset_y[index], tuft_wiggle=0)
        look = Look(
            openness=openness[index],
            brightness=1,
            rune_intensity=0 if index % SAD_RUNE_PERIOD < SAD_RUNE_DIM_FRAMES else 1,
            halo=0,
            slant=-2,
            brows=(0, 0),
        )
        frames.append(compose(pose, look, effects=partial(_sad_effects, index=index)))
    return ('emote_sad', 0.25, frames)


# ---------------------------------------------------------------- angry

STEAM_PUFF_LARGE: Final = ['.hHh.', 'hHHHh', 'hHHhP', '.PPP.']
STEAM_PUFF_SMALL: Final = ['.hh.', 'hHhP', '.PP.']
VEIN_BIG: Final = ['jj.jj', 'jJ.Jj', '.....', 'jJ.Jj', 'jj.jj']
VEIN_SMALL: Final = ['j.j', '.J.', 'j.j']
STEAM_CYCLE: Final = 4  # frames in one puff's life
STEAM_LARGE_FRAMES: Final = 2  # the first frames of a puff are the large puff
STEAM_RIGHT_X: Final = 27
BROW_DROP: Final = -1


def _angry_effects(canvas: Canvas, *, index: int) -> None:
    """Draw steam puffs from both sides and a throbbing vein."""
    rise = index % STEAM_CYCLE  # two puff cycles per loop, each puff rises as it fades
    left_x, right_x = 0, STEAM_RIGHT_X
    if rise < STEAM_LARGE_FRAMES:
        stamp(canvas, left=left_x, top=12 - rise * 3, rows=STEAM_PUFF_LARGE)
        stamp(canvas, left=right_x, top=12 - rise * 3, rows=STEAM_PUFF_LARGE)
    else:
        stamp(
            canvas, left=left_x + 1, top=5 - (rise - STEAM_LARGE_FRAMES) * 2, rows=STEAM_PUFF_SMALL
        )
        stamp(
            canvas, left=right_x + 1, top=5 - (rise - STEAM_LARGE_FRAMES) * 2, rows=STEAM_PUFF_SMALL
        )
    if index % 2:
        stamp(canvas, left=14, top=3, rows=VEIN_BIG)
    else:
        stamp(canvas, left=15, top=4, rows=VEIN_SMALL)


def angry_animation() -> Animation:
    """Brows slam down over narrowed blazing eyes, the head shakes, steam puffs from both sides.

    Returns:
        The animation.

    """
    head_offset_x = [0, -1, 0, 1, 0, -1, 0, 1]
    wiggle = [0, 1, 0, 1, 0, 1, 0, 1]
    beak_open = [0, 0, 1, 1, 0, 0, 1, 1]
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        pose = Pose(
            direction='s',
            head_offset_x=head_offset_x[index],
            head_offset_y=0,
            tuft_wiggle=wiggle[index],
        )
        look = Look(
            openness=3,
            brightness=3,
            rune_intensity=3,
            halo=2,
            slant=2,
            brows=(BROW_DROP, BROW_DROP),
            beak_open=beak_open[index],
        )
        frames.append(compose(pose, look, effects=partial(_angry_effects, index=index)))
    return ('emote_angry', 0.15, frames)


# ---------------------------------------------------------------- sleepy

Z_SMALL: Final = ['eee', '.e.', 'eee']
Z_MEDIUM: Final = ['cccc', '..c.', '.c..', 'cccc']
Z_LARGE: Final = ['ccccc', '...c.', '..c..', '.c...', 'ccccc']
Z_SMALL_LIFE: Final = 0.4  # a Z is small for the first part of its life, then medium...
Z_MEDIUM_LIFE: Final = 0.7  # ...then large


def _sleepy_effects(canvas: Canvas, *, index: int) -> None:
    """Draw two Zs drifting up and growing, half a loop apart."""
    for offset in (0, 4):
        life = ((index + offset) % FRAME_COUNT) / 8.0
        rise_y = round(13 - life * 11)
        if life < Z_SMALL_LIFE:
            stamp(canvas, left=28, top=rise_y, rows=Z_SMALL)
        elif life < Z_MEDIUM_LIFE:
            stamp(canvas, left=27, top=rise_y, rows=Z_MEDIUM)
        else:
            stamp(canvas, left=27, top=max(rise_y, 1), rows=Z_LARGE)


def sleepy_animation() -> Animation:
    """Lids sink and spring back as the head nods, the rune dims, Zs drift up and grow.

    Returns:
        The animation.

    """
    openness = [3, 2, 2, 1, 1, 0, 1, 2]
    head_offset_y = [0, 0, 1, 2, 2, 2, 1, 0]
    rune = [1, 1, 1, 0, 0, 0, 1, 1]
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        pose = Pose(direction='s', head_offset_y=head_offset_y[index], tuft_wiggle=0)
        look = Look(
            openness=openness[index],
            brightness=1 if openness[index] else 0,
            rune_intensity=rune[index],
            halo=1 if rune[index] else 0,
            slant=0,
        )
        frames.append(compose(pose, look, effects=partial(_sleepy_effects, index=index)))
    return ('emote_sleepy', 0.3, frames)


# ---------------------------------------------------------------- thinking

THOUGHT_BUBBLE_SMALL: Final = ['cc', 'cc']
THOUGHT_BUBBLE_MEDIUM: Final = ['cC', 'cc']
THOUGHT_BUBBLE_LARGE: Final = ['.cc.', 'cCCc', 'cCCc', '.cc.']
DOT_COUNT: Final = (1, 2, 3, 3, 1, 2, 3, 3)


def _thinking_effects(canvas: Canvas, *, index: int) -> None:
    """Draw a thought trail growing up and out of the head: three bubbles light in turn."""
    newest = DOT_COUNT[index] - 1
    stamp(canvas, left=27, top=11, rows=['C' if newest == 0 else 'c'])
    if newest >= 1:
        stamp(
            canvas,
            left=28,
            top=8,
            rows=THOUGHT_BUBBLE_SMALL if newest == 1 else THOUGHT_BUBBLE_MEDIUM,
        )
    if newest > 1:
        stamp(canvas, left=28, top=3, rows=THOUGHT_BUBBLE_LARGE)


def thinking_animation() -> Animation:
    """The AI loading animation: a light chases around the rune ring while the eyes scan.

    Three dots fill in beside the head.

    Returns:
        The animation.

    """
    ring = rune_ring_positions(Pose(direction='s'), canvas=new_canvas('s'))
    ring_length = len(ring)
    trail = ['C', 'C', 'c', 'c', 'c', 'e', 'e', 'd', 'd']
    glance = [-1, -1, 0, 1, 1, 1, 0, -1]
    head_offset_x = [0, 0, 0, 1, 1, 1, 0, 0]
    openness = [4, 4, 4, 3, 4, 4, 4, 3]
    wiggle = [0, 1, 1, 0, 0, 1, 1, 0]
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        head_position = (index * ring_length) // 4  # two laps per loop
        glow_cells = dict.fromkeys(ring, 'D')
        for offset, glyph in enumerate(trail):
            glow_cells[ring[(head_position - offset) % ring_length]] = glyph
        pose = Pose(
            direction='s',
            head_offset_x=head_offset_x[index],
            head_offset_y=0,
            tuft_wiggle=wiggle[index],
        )
        look = Look(
            openness=openness[index],
            brightness=3,
            rune_intensity=2,
            halo=1,
            slant=0,
            brows=(0, 2),
            glow_cells=glow_cells,
            glance=glance[index],
        )
        frames.append(compose(pose, look, effects=partial(_thinking_effects, index=index)))
    return ('emote_thinking', 0.2, frames)


# ---------------------------------------------------------------- idea

BULB_OFF: Final = ['.PPP.', 'PpppP', 'PpppP', 'PpppP', '.PpP.', '.yYy.', '..y..']
BULB_DIM: Final = ['.lll.', 'lYYYl', 'lY.Yl', 'lYYYl', '.lll.', '.yYy.', '..y..']
BULB_ON: Final = ['.lll.', 'lLLLl', 'lLLLl', 'lLLLl', '.lLl.', '.yYy.', '..y..']
RAYS_SMALL: Final = [(29, 1), (27, 2), (31, 2)]
RAYS_LARGE: Final = [(29, 0), (29, 1), (27, 2), (26, 1), (31, 2), (31, 1), (31, 5), (31, 7)]
# The bulb is lit from this frame on: the owl grins, the rune blazes, rays shine
BULB_LIT_FRAME: Final = 4
BULBS: Final = (None, BULB_OFF, BULB_DIM, BULB_OFF, BULB_ON, BULB_ON, BULB_ON, BULB_ON)
RAYS: Final = ((), (), (), (), RAYS_SMALL, RAYS_LARGE, RAYS_LARGE, RAYS_SMALL)


def _idea_effects(canvas: Canvas, *, index: int) -> None:
    """Draw the bulb over the head and its rays."""
    bulb = BULBS[index]
    if bulb:
        stamp(canvas, left=27, top=3, rows=bulb)
    for ray_x, ray_y in RAYS[index]:
        canvas.put(x=ray_x, y=ray_y, glyph='l', layer='effects')


def idea_animation() -> Animation:
    """A bulb blinks on over the head: wide eyes, raised brows, a hop, then a settled grin of rays.

    Returns:
        The animation.

    """
    body_offset_y = [0, 0, 0, 0, -1, 0, -1, 0]
    raise_by = [0, 1, 1, 1, 2, 2, 2, 1]
    beak_open = [0, 0, 0, 0, 1, 1, 1, 0]
    frames: list[list[str]] = []
    for index in range(FRAME_COUNT):
        lit = index >= BULB_LIT_FRAME
        pose = Pose(
            direction='s',
            body_offset_y=body_offset_y[index],
            head_offset_y=0,
            tuft_wiggle=1 if lit else 0,
        )
        look = Look(
            openness=4,
            brightness=3 if index >= 1 else 2,
            rune_intensity=3 if lit else 2,
            halo=2 if lit else 1,
            slant=-1 if 1 <= index < BULB_LIT_FRAME else 0,
            brows=(raise_by[index], raise_by[index]),
            beak_open=beak_open[index],
        )
        frames.append(
            compose(
                pose,
                look,
                shadow_radius=10.0 - 2.0 * (body_offset_y[index] < 0),
                effects=partial(_idea_effects, index=index),
            )
        )
    return ('emote_idea', 0.18, frames)


def animations() -> list[Animation]:
    """Return the five emotes of set B.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [
        sad_animation(),
        angry_animation(),
        sleepy_animation(),
        thinking_animation(),
        idea_animation(),
    ]
