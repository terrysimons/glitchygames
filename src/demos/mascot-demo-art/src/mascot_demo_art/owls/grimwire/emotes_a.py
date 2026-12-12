"""Grimwire emotes, set A: emote_happy, emote_laugh, emote_love, emote_surprised, emote_confused.

All five face the viewer (view 's').  Frames are built from the owl.py parts with the standard layer
order; expression changes come from custom lens interiors (arcs, hearts, wide eyes), raised brows,
an opening beak, a bobbing body and effects-layer symbols (sparkles, hearts, a "!" and a "?").

New colors (reserved glyphs for emotes_a): pink for love.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owls.grimwire.owl import (
    FRAME,
    LENS_SOCKET_HALF_HEIGHT,
    RUNE_CORE_RADIUS,
    Canvas,
    Cell,
    Lens,
    Pose,
    WingStyle,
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

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from mascot_demo_art.owl_sprite import Animation

PALETTE_EXTENSION: Final = {
    '8': (255, 111, 168),  # pink
    '9': (184, 46, 104),  # deep pink
    'f': (255, 194, 218),  # light pink
}

type Effect = Callable[[Canvas], None]
# A lens's content: draw_lens arguments, or a 5x5 pattern replacing its interior
type LensSpec = dict[str, int] | list[str]

# ------------------------------------------------ lens interiors (5x5, '.' = dark socket)

PATTERN_SIZE: Final = 5
ARC_HAPPY: Final = ['.....', '..C..', '.CcC.', 'Cc.cC', '.....']  # a joyful ^, two pixels thick
LAUGH_LEFT: Final = ['.cc..', '..cc.', '...Cc', '..cc.', '.cc..']  # a squeezed '>'
LAUGH_RIGHT: Final = ['..cc.', '.cc..', 'cC...', '.cc..', '..cc.']  # a squeezed '<'
HEART_EYE: Final = ['.8.8.', '8f888', '88888', '.898.', '..9..']
WIDE_EYE: Final = ['.CCC.', 'CCCCC', 'CCDDC', 'CCDDC', '.CCC.']  # surprise: big white, small pupil
SPIRAL: Final = ['.ccc.', 'c...c', 'c.C.c', 'c.ccc', '.cc..']


def rotate(pattern: list[str]) -> list[str]:
    """Turn a 5x5 pattern a quarter turn clockwise (the dizzy spiral).

    Returns:
        The turned pattern.

    """
    last = PATTERN_SIZE - 1
    return [
        ''.join(pattern[last - column][row] for column in range(PATTERN_SIZE))
        for row in range(PATTERN_SIZE)
    ]


# ---------------------------------------------------------------- effects-layer symbols

HEART_BIG: Final = ['.8.8.', '8f888', '88888', '.898.', '..9..']
HEART_SMALL: Final = ['8.8', '888', '.9.']
SPARKLE_SMALL: Final = ['.C.', 'CkC', '.C.']
SPARKLE_TINY: Final = ['k']
EXCLAMATION: Final = ['YY', 'YY', 'YY', 'Yy', '..', 'YY', 'Yy']
QUESTION: Final = ['.YYY.', 'YY.YY', '...YY', '..YY.', '..Y..', '.....', '..Y..']
DROPLET: Final = ['Cc', 'cc']

HAPPY_FRAMES: Final = 6
LAUGH_FRAMES: Final = 8
LOVE_FRAMES: Final = 8
SURPRISED_FRAMES: Final = 6
CONFUSED_FRAMES: Final = 8
# How far (rows) the owl's shadow shrinks per row the body rises
SHADOW_SHRINK_PER_ROW: Final = 0.7
BLUSH_ROWS_BELOW_LENS: Final = 4
BLUSH_COLUMNS: Final = (9, 10, 21, 22)
# The columns that keep the two brows apart when they are level or raised
BROW_GAP_COLUMNS: Final = (15, 16)


def stamp(canvas: Canvas, *, left: int, top: int, rows: list[str], outline: bool = True) -> None:
    """Draw a small symbol on the effects layer (screen coordinates in the south view)."""
    cells = {
        (left + column, top + row): glyph
        for row, text in enumerate(rows)
        for column, glyph in enumerate(text)
        if glyph != '.'
    }
    if outline:
        for cell in cells:
            x, y = cell
            for offset_x in (-1, 0, 1):
                for offset_y in (-1, 0, 1):
                    neighbor = (x + offset_x, y + offset_y)
                    if (
                        neighbor not in cells
                        and canvas.get(x=neighbor[0], y=neighbor[1], layer='effects') is None
                    ):
                        canvas.put(x=neighbor[0], y=neighbor[1], glyph='o', layer='effects')
    for (x, y), glyph in cells.items():
        canvas.put(x=x, y=y, glyph=glyph, layer='effects')


def rune_glow(pose: Pose, glyph_ring: str, glyph_core: str, *, canvas: Canvas) -> dict[Cell, str]:
    """Recolor the rune ring and core (pink for love).

    Returns:
        The glyph for each recolored cell.

    """
    center_x, center_y, _ = rune_projection(pose)
    cells = dict.fromkeys(rune_ring_positions(pose, canvas=canvas), glyph_ring)
    for x, y in canvas.cells():
        if math.hypot(x - center_x, y - center_y) <= RUNE_CORE_RADIUS:
            cells[x, y] = glyph_core
    return cells


# ---------------------------------------------------------------- frame renderer


def draw_lens_pattern(canvas: Canvas, lens: Lens, pattern: list[str]) -> None:
    """Replace a lens interior with a 5x5 pattern.  Cells outside the socket are left alone."""
    center_x, center_y, half_width = lens
    inner = half_width - 1.0
    for row, text in enumerate(pattern):
        for column, glyph in enumerate(text):
            x = int(center_x) - 2 + column
            y = int(center_y) - 2 + row
            if ((x - center_x) / inner) ** 2 + (
                (y - center_y) / LENS_SOCKET_HALF_HEIGHT
            ) ** 2 <= 1.0:
                canvas.put(x=x, y=y, glyph='D' if glyph == '.' else glyph)


def draw_eyes_custom(canvas: Canvas, pose: Pose, specs: Sequence[LensSpec]) -> None:
    """Spectacles with per-lens content: a dict of draw_lens arguments or a 5x5 pattern."""
    layout = lens_layout(pose)
    center_y = geometry(pose).head_center_y + 1.5
    first_x, _, first_half = layout[0]
    second_x, _, second_half = layout[1]
    for x in range(int(first_x + first_half) + 1, int(second_x - second_half) + 1):
        canvas.put(x=x, y=int(center_y) - 1, glyph='Y')  # the bridge
    for lens, spec in zip(layout, specs, strict=True):
        if isinstance(spec, dict):
            draw_lens(canvas, lens, **spec)
        else:
            draw_lens(canvas, lens, openness=4, brightness=2)
            draw_lens_pattern(canvas, lens, spec)


class Scene(BaseModel):
    """What differs between the south-facing frames of an emote."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_y: int = 0
    head_offset_x: int = 0
    head_offset_y: int = 0
    wiggle: int = 0
    eyes: tuple[LensSpec, LensSpec] | None = None  # None: normal open eyes
    rune: int = 2
    rune_glow: tuple[str, str] | None = None  # recolor the rune's (ring, core)
    brows: tuple[int, int] = (0, 0)
    slant: int = 1
    beak_open: int = 0
    wings: WingStyle = 'folded'
    flap: float = 0.0
    shadow_radius: float = 10.0
    halo: int = 1
    blush: bool = False
    brow_gap: bool = True  # keep the two brows apart: no unibrow when they are level or raised


def _draw_blush(canvas: Canvas, *, pose: Pose) -> None:
    """Draw rosy cheeks on the parchment face disc."""
    blush_y = int(geometry(pose).head_center_y + 1.5) + BLUSH_ROWS_BELOW_LENS
    for x in BLUSH_COLUMNS:
        canvas.put(x=x + pose.head_offset_x, y=blush_y, glyph='8')


def render(scene: Scene, *, extras: Sequence[Effect] = ()) -> list[str]:
    """Draw one south-facing frame.

    Returns:
        The frame's rows of glyphs.

    """
    pose = Pose(
        direction='s',
        body_offset_y=scene.body_offset_y,
        head_offset_x=scene.head_offset_x,
        head_offset_y=scene.head_offset_y,
        tuft_wiggle=scene.wiggle,
        left_foot_lift=max(0, -scene.body_offset_y),
        right_foot_lift=max(0, -scene.body_offset_y),
    )
    canvas = new_canvas('s')
    draw_shadow(canvas, radius_x=scene.shadow_radius)
    draw_tail(canvas, pose)
    draw_body(canvas, pose)
    draw_chest(canvas, pose)
    glow_cells = rune_glow(pose, *scene.rune_glow, canvas=canvas) if scene.rune_glow else None
    draw_rune(canvas, pose, intensity=scene.rune, glow_cells=glow_cells)
    draw_feet(canvas, pose)
    if scene.wings == 'folded':
        draw_wings_folded(canvas, pose)
    else:
        draw_wings_spread(canvas, pose, flap=scene.flap)
    draw_head(canvas, pose)
    draw_eyes_custom(canvas, pose, scene.eyes or ({}, {}))
    before_brows = GlyphGrid[str | None](fill=None, frame=FRAME)
    before_brows.copy_from(other=canvas.layers['body'])
    draw_brows(
        canvas, pose, left_raise=scene.brows[0], right_raise=scene.brows[1], slant=scene.slant
    )
    if scene.brow_gap:
        body = canvas.layers['body']
        for y in body.row_numbers():
            for x in BROW_GAP_COLUMNS:
                body.set(x=x, y=y, glyph=before_brows.get(x=x, y=y))
    if scene.blush:
        _draw_blush(canvas, pose=pose)
    draw_beak(canvas, pose, open_pixels=scene.beak_open)
    draw_ear_tufts(canvas, pose)
    for draw_extra in extras:
        draw_extra(canvas)
    return finish(canvas, halo=scene.halo)


def at(function: Callable[..., None], *arguments: object, **keywords: object) -> Effect:
    """Bind an effects function to its arguments (applied once the canvas exists).

    Returns:
        The effect, taking the canvas.

    """
    return lambda canvas: function(canvas, *arguments, **keywords)


# ---------------------------------------------------------------- the five emotes


def emote_happy() -> Animation:
    """A delighted hop: crouch, spring up with a chirp and sparkles, land, settle.  6 frames.

    Returns:
        The animation.

    """
    body = [1, -1, -2, -1, 0, 0]
    wings: list[WingStyle] = ['folded', 'folded', 'spread', 'folded', 'folded', 'folded']
    rune = [2, 2, 3, 3, 2, 2]
    beak_open = [0, 1, 1, 1, 0, 0]
    blush = [False, False, True, True, True, False]
    sparkles: list[list[Effect]] = [
        [],
        [at(stamp, left=2, top=6, rows=SPARKLE_SMALL, outline=False)],
        [
            at(stamp, left=2, top=4, rows=SPARKLE_SMALL, outline=False),
            at(stamp, left=28, top=11, rows=SPARKLE_SMALL, outline=False),
        ],
        [
            at(stamp, left=27, top=5, rows=SPARKLE_SMALL, outline=False),
            at(stamp, left=3, top=9, rows=SPARKLE_TINY, outline=False),
        ],
        [at(stamp, left=28, top=3, rows=SPARKLE_TINY, outline=False)],
        [],
    ]
    frames: list[list[str]] = []
    for index in range(HAPPY_FRAMES):
        scene = Scene(
            body_offset_y=body[index],
            head_offset_y=0,
            wiggle=index % 2,
            eyes=(ARC_HAPPY, ARC_HAPPY),
            wings=wings[index],
            flap=0.6,
            rune=rune[index],
            brows=(1, 1) if index else (0, 0),
            slant=0,
            beak_open=beak_open[index],
            shadow_radius=10.0 + SHADOW_SHRINK_PER_ROW * min(body[index], 0),
            blush=blush[index],
        )
        frames.append(render(scene, extras=sparkles[index]))
    return ('emote_happy', 0.15, frames)


def emote_laugh() -> Animation:
    """Shaking with laughter: squeezed '> <' eyes, head back, beak gaping, tears flung.  8 frames.

    Returns:
        The animation.

    """
    shake = [-1, 1, -1, 1, -1, 1, -1, 1]
    bounce = [0, -1, 0, -1, 0, -1, 0, -1]
    left_path = [(5, 12), (3, 10), (1, 9)]
    right_path = [(25, 12), (27, 10), (29, 9)]
    frames: list[list[str]] = []
    for index in range(LAUGH_FRAMES):
        extras: list[Effect] = []
        left_step = index % 4
        right_step = (index + 2) % 4
        if left_step < len(left_path):
            extras.append(
                at(
                    stamp,
                    left=left_path[left_step][0],
                    top=left_path[left_step][1],
                    rows=DROPLET,
                    outline=False,
                )
            )
        if right_step < len(right_path):
            extras.append(
                at(
                    stamp,
                    left=right_path[right_step][0],
                    top=right_path[right_step][1],
                    rows=DROPLET,
                    outline=False,
                )
            )
        side = 2 if index % 2 else 29  # shake marks beside the body
        extras.append(at(stamp, left=side, top=17, rows=['k', 'k', 'k'], outline=False))
        scene = Scene(
            body_offset_y=bounce[index],
            head_offset_x=shake[index],
            head_offset_y=-1 if index % 2 else 0,
            wiggle=index % 2,
            eyes=(LAUGH_LEFT, LAUGH_RIGHT),
            rune=3 if index % 2 else 2,
            brows=(2, 2),
            slant=0,
            beak_open=3 if index % 2 == 0 else 2,
            shadow_radius=10.0 + SHADOW_SHRINK_PER_ROW * bounce[index],
            blush=True,
        )
        frames.append(render(scene, extras=extras))
    return ('emote_laugh', 0.1, frames)


def emote_love() -> Animation:
    """Heart-eyed and swooning: pink hearts, pink rune, blush, hearts drifting up.  8 frames.

    Returns:
        The animation.

    """
    sway = [0, 0, 1, 1, 0, 0, -1, -1]
    frames: list[list[str]] = []
    for index in range(LOVE_FRAMES):
        beat = index % 4 in {1, 2}
        right_y = 14 - 2 * index
        left_y = 14 - 2 * ((index + 4) % 8)
        extras = [
            at(stamp, left=27, top=right_y, rows=HEART_BIG),
            at(stamp, left=2, top=left_y, rows=HEART_SMALL),
        ]
        pulse = HEART_EYE if beat else [row.replace('f', '8') for row in HEART_EYE]
        glow_glyph = 'f' if beat else '8'
        scene = Scene(
            body_offset_y=-1 if beat else 0,
            head_offset_x=sway[index],
            head_offset_y=0,
            wiggle=index % 2,
            eyes=(pulse, pulse),
            rune=3 if beat else 2,
            rune_glow=(glow_glyph, glow_glyph),
            brows=(1, 1),
            slant=-1,
            shadow_radius=10.0 - SHADOW_SHRINK_PER_ROW * beat,
            blush=True,
        )
        frames.append(render(scene, extras=extras))
    return ('emote_love', 0.18, frames)


def emote_surprised() -> Animation:
    """A startled jump: eyes go wide, brows shoot up, beak gapes, a '!' pops up.  6 frames.

    Returns:
        The animation.

    """
    body = [0, -2, -2, -1, 0, 0]
    shown = [False, True, True, True, True, False]
    wide_frames = {1, 2, 3, 4}
    frames: list[list[str]] = []
    for index in range(SURPRISED_FRAMES):
        wide = index in wide_frames
        extras: list[Effect] = []
        if shown[index]:
            extras.append(at(stamp, left=27, top=3 - (1 if index == 1 else 0), rows=EXCLAMATION))
            if index in {1, 2}:
                extras.append(at(stamp, left=1, top=5, rows=['k.k', '.k.', 'k.k'], outline=False))
        scene = Scene(
            body_offset_y=body[index],
            head_offset_y=-1 if index in {1, 2} else 0,
            wiggle=1 if index in {1, 2} else 0,
            eyes=(WIDE_EYE, WIDE_EYE) if wide else ({'brightness': 3}, {'brightness': 3}),
            rune=3 if wide else 2,
            brows=(3, 3) if wide else (1, 1),
            slant=0 if wide else 1,
            beak_open=3 if wide else 0,
            shadow_radius=10.0 + SHADOW_SHRINK_PER_ROW * min(body[index], 0),
        )
        frames.append(render(scene, extras=extras))
    return ('emote_surprised', 0.14, frames)


def emote_confused() -> Animation:
    """Puzzled: head tilts, eyes wander, one brow cocked, then dizzy spirals; a '?' bobs.  8 frames.

    Returns:
        The animation.

    """
    tilt = [0, -1, -1, 0, 1, 1, 0, 0]
    glance = [0, -1, -1, 0, 1, 1, 0, 0]
    right_openness = [4, 4, 3, 4, 4, 4, 3, 4]  # the right lens droops on frames 2 and 6
    spiral: list[list[str] | None] = [
        None,
        None,
        None,
        SPIRAL,
        rotate(SPIRAL),
        rotate(rotate(SPIRAL)),
        rotate(rotate(rotate(SPIRAL))),
        None,
    ]
    frames: list[list[str]] = []
    for index in range(CONFUSED_FRAMES):
        pattern = spiral[index]
        eyes: tuple[LensSpec, LensSpec] = (
            (pattern, pattern)
            if pattern
            else (
                {'openness': 4, 'brightness': 2, 'glance': glance[index]},
                {'openness': right_openness[index], 'brightness': 2, 'glance': glance[index]},
            )
        )
        scene = Scene(
            body_offset_y=0,
            head_offset_x=tilt[index],
            head_offset_y=0,
            wiggle=index % 2,
            eyes=eyes,
            rune=2 if index % 2 else 1,
            brows=(3, 0),
            slant=1 if pattern is None else 0,
            brow_gap=False,
            beak_open=1 if index in {3, 6} else 0,
        )
        frames.append(
            render(scene, extras=[at(stamp, left=27, top=2 + (index % 2), rows=QUESTION)])
        )
    return ('emote_confused', 0.2, frames)


def animations() -> list[Animation]:
    """Return the five emotes of set A.

    Returns:
        ``(namespace, frame interval, frames)`` for each.

    """
    return [emote_happy(), emote_laugh(), emote_love(), emote_surprised(), emote_confused()]
