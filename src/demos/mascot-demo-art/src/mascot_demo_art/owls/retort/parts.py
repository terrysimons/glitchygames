"""Retort: palette and drawing API for the glyph-grid owl.

Design: an alchemist's round-bottomed glass flask that is also an owl. The body is a glass bulb
half full of bubbling chartreuse liquid; the flask neck is the head, stoppered by a cork that is
the crest. Two copper spouts are the ear tufts, copper tubing wraps the neck and curls into a tail
coil, and the wings are copper feather fans. Big sarcastic eyes sit on the glass above the liquid:
heavy lids, one eyebrow always a little higher than the other. Lucid cyan (#4FE3FF) is the iris,
a cyan bubble in the liquid and the drop at the tail tip.

Everything is a function of the facing direction (a ground-plane vector). Wings, tail, tufts,
eyes and the back label are placed from that vector, so the eight directions come from one code
path. West views are drawn natively (not mirrored), so the light stays upper left.

Conventions: x grows right, y grows down, the figure is drawn in the square 0 to 31, and a frame
is a list of strings of glyphs, the owl's FRAME in size (the figure at its center).
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS
from mascot_demo_art.owl_sprite import TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=32, height=34)
OUTLINE: Final = 'o'
CLEAR: Final = '.'

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Shape = dict[Cell, str]
# A named sprite and where its top-left goes
type Stamp = tuple[str, int, int]


# Facing as a ground-plane vector (east, south). South faces the viewer.
FACING: Final[dict[str, Point]] = {
    's': (0.0, 1.0),
    'se': (0.7, 0.7),
    'e': (1.0, 0.0),
    'ne': (0.7, -0.7),
    'n': (0.0, -1.0),
    'nw': (-0.7, -0.7),
    'w': (-1.0, 0.0),
    'sw': (-0.7, 0.7),
}
# Where the tail coil points on screen (dx, dy relative to its base) for each direction.
TAIL_VECTOR: Final[dict[str, Point]] = {
    's': (8.0, 0.0),
    'se': (-9.0, -1.0),
    'e': (-10.0, 0.0),
    'ne': (-8.0, 3.0),
    'n': (0.0, 4.0),
    'nw': (8.0, 3.0),
    'w': (10.0, 0.0),
    'sw': (9.0, -1.0),
}

PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),  # transparency key
    'o': (30, 24, 42, 255),  # outline
    # glass ramp, light to dark
    'g': (226, 248, 242, 255),
    'G': (182, 228, 226, 255),
    'h': (138, 200, 210, 255),
    'H': (98, 164, 184, 255),
    'i': (68, 124, 152, 255),
    'I': (48, 92, 122, 255),
    # liquid ramp, light to dark (chartreuse)
    'l': (240, 255, 130, 255),
    'L': (204, 240, 64, 255),
    'm': (158, 208, 46, 255),
    'M': (114, 168, 42, 255),
    'n': (80, 128, 46, 255),
    'N': (54, 92, 50, 255),
    # copper ramp, light to dark
    'c': (255, 208, 154, 255),
    'C': (236, 152, 88, 255),
    'd': (196, 106, 54, 255),
    'D': (140, 68, 42, 255),
    'e': (96, 46, 38, 255),
    # cork ramp, light to dark
    'k': (234, 190, 134, 255),
    'K': (202, 152, 96, 255),
    'j': (160, 112, 70, 255),
    'J': (112, 74, 52, 255),
    # eyes: white, shaded white, pupil, Lucid cyan iris, dark cyan
    'w': (252, 250, 238, 255),
    'W': (206, 208, 220, 255),
    'p': (26, 22, 40, 255),
    'y': (79, 227, 255, 255),
    'Y': (34, 146, 194, 255),
    # beak and feet: amber
    'b': (255, 208, 72, 255),
    'B': (226, 148, 32, 255),
    'a': (168, 96, 30, 255),
    # ground shadow
    's': (16, 20, 36, 96),
    # emote colors
    'r': (232, 64, 56, 255),  # anger red
    'R': (160, 36, 48, 255),
    'q': (146, 204, 255, 255),  # tear blue
    'Q': (84, 144, 232, 255),
    't': (255, 232, 92, 255),  # bulb yellow
    'T': (255, 182, 42, 255),
    'u': (180, 144, 242, 255),  # confusion violet
    'U': (120, 90, 192, 255),
    'v': (255, 104, 112, 255),  # heart coral
    'V': (196, 48, 72, 255),
    'z': (244, 247, 252, 255),  # steam white
    'Z': (184, 194, 214, 255),
})

LIGHT: Final = (-0.55, -0.6, 0.58)

SPRITES: Final[dict[str, tuple[str, ...]]] = {
    'heart': ('.vv.vv.', 'vvvvvvv', 'vVvvvvV', '.vvvvv.', '..vvv..', '...v...'),
    'heart_small': ('.v.v.', 'vvvvv', '.vvv.', '..v..'),
    'question': ('.uuu.', 'u...u', '...uu', '..uu.', '..u..', '.....', '..u..'),
    'exclaim': ('rr', 'rr', 'rr', 'rr', '..', 'rr'),
    'exclaim_yellow': ('tt', 'tt', 'tt', 'tt', '..', 'tt'),
    'sparkle': ('..t..', '..t..', 'ttwtt', '..t..', '..t..'),
    'sparkle_small': ('.t.', 'twt', '.t.'),
    'zed_big': ('zzzz', '..zZ', '.zZ.', 'zzzz'),
    'zed_small': ('zzz', '.zZ', 'zzz'),
    'tear': ('q', 'q', 'Q'),
    'drop': ('.q.', 'qqq', 'qQq', '.Q.'),
    'anger': ('r.r.r', '.rrr.', 'r.r.r', '.rrr.', 'r.r.r'),
    'dot': ('yy', 'yY'),
    'dot_dim': ('II', 'II'),
    'puff': ('.zz.', 'zzzz', 'zZZz', '.zz.'),
    'puff_small': ('zz', 'zZ'),
    'bulb': ('.ttt.', 'tt.tt', 't.t.t', 'ttttt', '.tTt.', '.TTT.', '.eee.', '..e..'),
    'ray': ('t', 't'),
    'bubble_big': ('.Gg.', 'g..H', 'g..H', '.HH.'),
    'cyan_spark': ('.y.', 'yYy', '.y.'),
}

# Ground shadow: half width by size, centered on the frame's middle column at this row
SHADOW_HALF_WIDTHS: Final = {1: 4, 2: 6, 3: 8}
SHADOW_CENTER_X: Final = 16
SHADOW_ROW: Final = 30

# Tail coil: samples along its helix; every fifth block pair (the first two) catches the light
TAIL_SAMPLES: Final = 18
TAIL_HIGHLIGHT_PERIOD: Final = 5
TAIL_HIGHLIGHT_STEPS: Final = 2
# A tail pointing this many pixels down the screen is drawn over the bulb
TAIL_IN_FRONT_FROM: Final = 1.5

# Wings: spread above this angle (radians), folded at or below it
WING_SPREAD_ABOVE: Final = -1.0
FAN_SPREAD: Final = 0.34
FAN_FOLDED: Final = 0.05
FEATHER_WIDTH_SPREAD: Final = 3.0
FEATHER_WIDTH_FOLDED: Final = 2.5
# Five feathers, drawn outermost first; the middle one is the longest
FEATHER_ORDER: Final = (0, 4, 1, 3, 2)
FEATHER_LENGTHS: Final = (0.74, 0.88, 1.0, 0.9, 0.78)
FEATHER_MIDDLE: Final = 2
# Feather shading: lit toward the light near the base, dark away from it and at the tip
FEATHER_LIT_LIGHT: Final = 0.3
FEATHER_LIT_ALONG: Final = 0.75
FEATHER_DARK_LIGHT: Final = -0.45
FEATHER_DARK_ALONG: Final = 0.88
# A wing whose side vector points this far toward the viewer is on the near side
WING_NEAR_FROM: Final = 0.2

# Eye modes drawn as a mark instead of a white with an iris
CLOSED_EYE_MODES: Final = frozenset({'heart', 'happy', 'squeeze', 'closed'})
HAPPY_ARC: Final[tuple[Cell, ...]] = ((-2, 1), (-1, 0), (0, -1), (1, 0), (2, 1))
SQUEEZE_CHEVRON: Final[tuple[Cell, ...]] = ((0, -2), (1, -1), (2, 0), (1, 1), (0, 2))
CLOSED_LID: Final[tuple[Cell, ...]] = ((-3, 0), (-2, 1), (-1, 1), (0, 1), (1, 1), (2, 0))
SPIRAL_STEPS: Final[tuple[Cell, ...]] = ((0, -1), (1, -1), (1, 0), (0, 0))
# The iris follows the look vector up to this many pixels
LOOK_LIMIT: Final = 1.5
PUPIL_RADIUS: Final = 0.75
# An open eye whose lid is this far down draws as closed; a lid under the other value is not drawn
LID_CLOSED_FROM: Final = 0.9
LID_VISIBLE_FROM: Final = 0.02
LID_GLYPHS: Final = frozenset({'D', 'o'})

# The owl faces sideways when its east-west facing is above this; the face shows above the other
PROFILE_FROM: Final = 0.5
FACE_VISIBLE_FROM: Final = 0.3

# Flask: the rim sits this many rows above the bulb, the neck is never narrower than this
NECK_HEIGHT: Final = 6
NECK_HALF_WIDTH: Final = 3.4
GLASS_GLYPHS: Final = 'gGhH'
LIQUID_GLYPHS: Final = 'lLmMnN'
# Edge pixels more than this far from the middle are shaded to the side they are on
EDGE_SHADE_FROM: Final = 0.2
FOOT_OFFSETS: Final = (-3.5, 2.5)
TUCKED_FOOT_OFFSETS: Final = (-2, 1)
# Bubbles: (offset from the middle, start of the rise 0..1, big)
BUBBLES: Final = (
    (-4.0, 0.0, True),
    (2.0, 0.33, True),
    (5.0, 0.66, False),
    (-1.0, 0.5, False),
    (-6.0, 0.8, False),
)
# Neck ring: where it is lit or in shadow
RING_LIGHT_UNTIL: Final = -0.3
RING_SHADE_FROM: Final = 0.5
# An ear spout leans the way its side faces once that is more than this
SPOUT_LEAN_FROM: Final = 0.3
CORK_ROWS: Final = 3
CORK_BOTTOM_ROW: Final = 2
# The bottom row of the cork is one step darker than the rows above it
CORK_BOTTOM_SHADE: Final = {'k': 'K', 'K': 'j', 'j': 'J'}
# The parchment label's two lit columns, then its body, then its shaded columns
LABEL_LIT_COLUMNS: Final = 2
LABEL_WIDTH: Final = 7
LABEL_HEIGHT: Final = 6
LABEL_SHADE_FROM: Final = 5


# How a pose draws the eyes
type EyeMode = Literal['open', 'happy', 'squeeze', 'closed', 'heart', 'wide', 'spiral']


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing flask."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    squash: float = 0.0  # bulb gets shorter (and a little wider) by this many pixels
    tilt: int = 0  # cork and neck lean, pixels
    cork_offset_y: int = 0  # cork pops up (negative)
    lid: float = 0.35  # 0 open ... 1 closed
    lid_slant: float = 0.0  # + angry (inner corners lower), - sad
    eye_mode: EyeMode = 'open'  # open, happy, squeeze, closed, heart, wide, spiral
    look: Point = (0.0, 0.0)
    brow_left: int = 0  # + raises
    brow_right: int = 1
    brow_color: str = 'e'
    beak_open: int = 0
    wing_angle: float = -1.35  # radians above horizontal; about -1.4 is folded
    wing_length: float = 7.5
    wing_left_angle: float | None = None  # overrides wing_angle for the screen-left (or west) wing
    feet: Cell = (0, 0)  # lift in pixels, left foot then right
    tuck_feet: bool = False
    shadow: int = 2  # 0 none, 1 small, 2 normal, 3 wide
    tail_phase: float = 0.0
    bubble_phase: float = 0.0
    bubble_speed: int = 1
    slosh: float = 0.0
    level: float = 0.0  # liquid surface offset, negative is fuller
    glow: int = 0  # brightens the liquid by this many ramp steps
    stamps: tuple[Stamp, ...] = ()
    cyan_bubble_phase: float = 0.0
    wings_behind: bool = False  # draw spread wings behind the body (keeps the face clear)
    spout_lift: int = 0  # ear spouts lift (negative) or droop (positive)


class Canvas:
    """Glyphs over Retort's frame (a ``canvas_bounds.GlyphGrid``); off-grid paints drop."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY, frame=FRAME)

    def put(self, *, x: int, y: int, glyph: str) -> None:
        """Write one pixel (dropped outside the canvas, and recorded while measured)."""
        self.grid.set(x=x, y=y, glyph=glyph)

    def glyph_at(self, *, x: int, y: int) -> str:
        """Return the glyph at a pixel (the key outside the canvas).

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def paint(self, *, shape: Shape) -> None:
        """Write every pixel of a shape."""
        for (x, y), glyph in shape.items():
            self.put(x=x, y=y, glyph=glyph)

    def stamp(self, *, name: str, x: int, y: int) -> None:
        """Stamp a named sprite with its top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(SPRITES[name]):
            for column_index, glyph in enumerate(row):
                if glyph != CLEAR:
                    self.put(x=x + column_index, y=y + row_index, glyph=glyph)

    def rows(self) -> list[str]:
        """Return the canvas as strings of glyphs (the owl's frame, or more while measured).

        Returns:
            The rows.

        """
        return self.grid.rows()


def outline_of(*, shape: Shape, glyph: str = OUTLINE) -> Shape:
    """Return the ring of pixels just outside a shape.

    Returns:
        The ring, in ``glyph``.

    """
    ring: Shape = {}
    for x, y in shape:
        for step_x, step_y in NEIGHBOR_STEPS:
            neighbor = (x + step_x, y + step_y)
            if neighbor not in shape:
                ring[neighbor] = glyph
    return ring


def with_outline(shape: Shape) -> Shape:
    """Return a shape with its outline added.

    Returns:
        The shape and its ring.

    """
    combined = dict(shape)
    combined.update(outline_of(shape=shape))
    return combined


def clamp(value: float, *, low: float, high: float) -> float:
    """Return ``value`` limited to ``low`` .. ``high``.

    Returns:
        The limited value.

    """
    return max(low, min(high, value))


def pick(*, ramp: str, brightness: float) -> str:
    """Pick a glyph from a light-to-dark ramp by brightness (-1 dark to 1 light).

    Returns:
        The glyph.

    """
    index = int((1.0 - clamp(brightness, low=-1.0, high=1.0)) / 2.0 * len(ramp))
    return ramp[min(index, len(ramp) - 1)]


class Capsule(BaseModel):
    """A tapered capsule: a segment whose radius runs from one end's to the other's."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    start: Point
    end: Point
    start_radius: float
    end_radius: float
    length: float  # of the segment, never zero
    unit: Point  # the segment's direction


def make_capsule(*, start: Point, end: Point, start_radius: float, end_radius: float) -> Capsule:
    """Build a capsule, working out the segment's length and direction.

    Returns:
        The capsule.

    """
    length = math.hypot(end[0] - start[0], end[1] - start[1]) or 1.0
    return Capsule(
        start=start,
        end=end,
        start_radius=start_radius,
        end_radius=end_radius,
        length=length,
        unit=((end[0] - start[0]) / length, (end[1] - start[1]) / length),
    )


def _capsule_sample(capsule: Capsule, *, x: int, y: int) -> tuple[float, float] | None:
    """Return (along 0..1, offset toward the light) if the pixel is inside the capsule.

    Returns:
        The two values, or None outside.

    """
    start_x, start_y = capsule.start
    unit_x, unit_y = capsule.unit
    from_start_x, from_start_y = x + 0.5 - start_x, y + 0.5 - start_y
    along = clamp(
        (from_start_x * unit_x + from_start_y * unit_y) / capsule.length, low=0.0, high=1.0
    )
    radius = capsule.start_radius + (capsule.end_radius - capsule.start_radius) * along
    axis_x = start_x + unit_x * capsule.length * along
    axis_y = start_y + unit_y * capsule.length * along
    offset_x, offset_y = x + 0.5 - axis_x, y + 0.5 - axis_y
    if math.hypot(offset_x, offset_y) > radius:
        return None
    return along, (offset_x * LIGHT[0] + offset_y * LIGHT[1]) / (radius or 1.0)


def capsule_pixels(capsule: Capsule) -> Iterator[tuple[Cell, float, float]]:
    """Walk the pixels of a capsule.

    Yields:
        ``(pixel, along 0..1, offset toward the light)``.

    """
    start_x, start_y = capsule.start
    end_x, end_y = capsule.end
    reach = int(max(capsule.start_radius, capsule.end_radius) + 2)
    for y in range(int(min(start_y, end_y)) - reach, int(max(start_y, end_y)) + reach + 1):
        for x in range(int(min(start_x, end_x)) - reach, int(max(start_x, end_x)) + reach + 1):
            sample = _capsule_sample(capsule, x=x, y=y)
            if sample is not None:
                yield (x, y), sample[0], sample[1]


class WingSpec(BaseModel):
    """Where one wing is drawn and whether it goes in front of the body."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    tip: Point
    in_front: bool
    angle: float

    @property
    def is_open(self) -> bool:
        """Whether the wing is spread rather than folded.

        Returns:
            True when spread.
        """
        return self.angle > WING_SPREAD_ABOVE

    @property
    def fan(self) -> float:
        """The angle between neighboring feathers.

        Returns:
            Radians.
        """
        return FAN_SPREAD if self.is_open else FAN_FOLDED

    @property
    def width(self) -> float:
        """The feather width at its base.

        Returns:
            Pixels.
        """
        return FEATHER_WIDTH_SPREAD if self.is_open else FEATHER_WIDTH_FOLDED


def _feather_glyph(*, along: float, toward_light: float, body_glyph: str) -> str:
    """Shade one feather pixel: lit near the base, dark on the shadow side and at the tip.

    Returns:
        The glyph.
    """
    if toward_light > FEATHER_LIT_LIGHT and along < FEATHER_LIT_ALONG:
        return 'c'
    if toward_light < FEATHER_DARK_LIGHT or along > FEATHER_DARK_ALONG:
        return 'D'
    return body_glyph


def draw_wing(canvas: Canvas, *, wing: WingSpec) -> None:
    """Draw a copper feather fan from base to tip: five tapered capsules, outlined as one piece."""
    base, tip = wing.base, wing.tip
    direction = math.atan2(tip[1] - base[1], tip[0] - base[0])
    length = math.hypot(tip[0] - base[0], tip[1] - base[1])
    shape: Shape = {}
    for feather in FEATHER_ORDER:
        angle = direction + (feather - FEATHER_MIDDLE) * wing.fan
        reach = length * FEATHER_LENGTHS[feather]
        end = (base[0] + math.cos(angle) * reach, base[1] + math.sin(angle) * reach)
        start = (base[0] + math.cos(angle) * 1.2, base[1] + math.sin(angle) * 1.2)
        body_glyph = 'd' if feather % 2 else 'C'
        feather_capsule = make_capsule(
            start=start, end=end, start_radius=wing.width * 0.5, end_radius=wing.width * 0.28
        )
        for pixel, along, toward_light in capsule_pixels(feather_capsule):
            shape[pixel] = _feather_glyph(
                along=along, toward_light=toward_light, body_glyph=body_glyph
            )
    canvas.paint(shape=with_outline(shape))


def _tail_block_glyph(*, offset_x: int, offset_y: int, highlight: bool) -> str:
    """Return the glyph of one pixel of a tail 2x2 block: lit top left, dark bottom right.

    Returns:
        The glyph.
    """
    if offset_x == 0 and offset_y == 0:
        return 'c' if highlight else 'C'
    if offset_x == 1 and offset_y == 1:
        return 'd'
    return 'C'


def tail_coil(canvas: Canvas, *, base: Point, vector: Point, phase: float) -> None:
    """Draw copper tubing as a curly tail: a helix of 2x2 blocks, a cyan drop at the tip."""
    shape: Shape = {}
    length = math.hypot(*vector) or 1.0
    unit_x, unit_y = vector[0] / length, vector[1] / length
    perpendicular = (-unit_y, unit_x)
    last = (0, 0)
    for step in range(TAIL_SAMPLES + 1):
        along = step / TAIL_SAMPLES
        swing = math.sin(math.tau * (along * 1.5 + phase)) * 2.6 * (0.35 + 0.65 * along)
        x = base[0] + vector[0] * along + perpendicular[0] * swing
        y = base[1] + vector[1] * along + perpendicular[1] * swing
        last = (math.floor(x), math.floor(y))
        highlight = step % TAIL_HIGHLIGHT_PERIOD < TAIL_HIGHLIGHT_STEPS
        for offset_x in (0, 1):
            for offset_y in (0, 1):
                shape[last[0] + offset_x, last[1] + offset_y] = _tail_block_glyph(
                    offset_x=offset_x, offset_y=offset_y, highlight=highlight
                )
    shape[last[0] + 1, last[1] + 1] = 'y'
    shape[last[0] + 1, last[1]] = 'y'
    canvas.paint(shape=with_outline(shape))


class Eye(BaseModel):
    """One eye: its center, its radius and which side of the face it is on."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center: Point
    radius: float
    side: int  # -1 for the screen-left eye, +1 for the screen-right eye


def _eye_disc(*, eye: Eye) -> tuple[Shape, Shape]:
    """Return the eye's outline ring and its white, shaded toward the lower right.

    Returns:
        ``(ring, fill)``.
    """
    center_x, center_y = eye.center
    radius = eye.radius
    ring: Shape = {}
    fill: Shape = {}
    reach = int(radius) + 2
    for y in range(int(center_y) - reach, int(center_y) + reach + 1):
        for x in range(int(center_x) - reach, int(center_x) + reach + 1):
            distance = math.hypot(x + 0.5 - center_x, y + 0.5 - center_y)
            if distance <= radius:
                shaded = (x + 0.5 - center_x) * 0.6 + (y + 0.5 - center_y) * 0.8 > radius * 0.55
                fill[x, y] = 'W' if shaded else 'w'
            elif distance <= radius + 1.0:
                ring[x, y] = OUTLINE
    return ring, fill


def _draw_closed_eye(canvas: Canvas, *, eye: Eye, mode: str) -> None:
    """Draw a heart, a happy arc, a squeezed chevron or a closed lid in place of an eye."""
    center_x, center_y = eye.center
    if mode == 'heart':
        canvas.stamp(name='heart_small', x=round(center_x - 2.5), y=round(center_y - 2.0))
        return
    pixel_x, pixel_y = round(center_x), round(center_y)
    if mode == 'happy':  # ^ shape arc, cyan underline glint
        for step_x, step_y in HAPPY_ARC:
            canvas.put(x=pixel_x + step_x, y=pixel_y + step_y, glyph='p')
        canvas.put(x=pixel_x, y=pixel_y, glyph='y')
    elif mode == 'squeeze':  # > or < pointing inward
        inward = -eye.side
        for step_x, step_y in SQUEEZE_CHEVRON:
            canvas.put(
                x=pixel_x + inward * step_x - (1 if inward < 0 else 0),
                y=pixel_y + step_y,
                glyph='p',
            )
    else:
        for step_x, step_y in CLOSED_LID:
            canvas.put(x=pixel_x + step_x, y=pixel_y + step_y, glyph='p')


def _draw_iris(canvas: Canvas, *, eye: Eye, pose: Pose, fill: Shape) -> None:
    """Draw the iris, pupil, spiral and glint, looking where the pose looks."""
    center_x, center_y = eye.center
    mode = pose.eye_mode
    look_x = clamp(pose.look[0], low=-LOOK_LIMIT, high=LOOK_LIMIT)
    look_y = clamp(pose.look[1], low=-LOOK_LIMIT, high=LOOK_LIMIT)
    wide = mode == 'wide'
    iris_radius = 1.4 if wide else 1.6
    iris_x = center_x + look_x * eye.radius * 0.45
    iris_y = center_y + look_y * eye.radius * 0.45 + 0.3
    for x, y in fill:
        distance = math.hypot(x + 0.5 - iris_x, y + 0.5 - iris_y)
        if distance <= iris_radius:
            canvas.put(x=x, y=y, glyph='p' if distance <= PUPIL_RADIUS and not wide else 'y')
    if mode == 'spiral':  # a dark swirl in place of the iris
        for step_x, step_y in SPIRAL_STEPS:
            canvas.put(x=round(center_x) + step_x - 1, y=round(center_y) + step_y, glyph='p')
    if wide:
        canvas.put(x=int(iris_x), y=int(iris_y), glyph='p')
    glint = (round(iris_x - 0.9), round(iris_y - 1.0))  # specular
    if glint in fill and not wide:
        canvas.put(x=glint[0], y=glint[1], glyph='w')


def _lid_threshold(*, eye: Eye, pose: Pose, cell: Cell) -> tuple[float, float]:
    """Return a pixel's height from the eye's center and the lid's edge there.

    Returns:
        ``(relative_y, threshold)``: the pixel is under the lid when relative_y is below it.
    """
    relative_x = cell[0] + 0.5 - eye.center[0]
    relative_y = cell[1] + 0.5 - eye.center[1]
    threshold = -eye.radius + pose.lid * 2 * eye.radius + pose.lid_slant * relative_x * (-eye.side)
    return relative_y, threshold


def _draw_lid(canvas: Canvas, *, eye: Eye, pose: Pose, fill: Shape) -> None:
    """Draw the lid over the white, with an angry or sad slant, and a shaded edge under it."""
    for cell in fill:
        relative_y, threshold = _lid_threshold(eye=eye, pose=pose, cell=cell)
        if relative_y < threshold:
            canvas.put(x=cell[0], y=cell[1], glyph='D')
    for x, y in fill:
        relative_y, threshold = _lid_threshold(eye=eye, pose=pose, cell=(x, y))
        if (
            threshold - 1.0 <= relative_y < threshold
            and (x, y + 1) in fill
            and canvas.glyph_at(x=x, y=y + 1) not in LID_GLYPHS
        ):
            canvas.put(x=x, y=y, glyph='e')


def draw_eye(canvas: Canvas, *, eye: Eye, pose: Pose) -> None:
    """Draw one eye in the pose's mode, with its lid."""
    mode = pose.eye_mode
    if mode == 'open' and pose.lid >= LID_CLOSED_FROM:
        mode = 'closed'
    if mode in CLOSED_EYE_MODES:
        _draw_closed_eye(canvas, eye=eye, mode=mode)
        return
    ring, fill = _eye_disc(eye=eye)
    canvas.paint(shape=ring)
    canvas.paint(shape=fill)
    _draw_iris(canvas, eye=eye, pose=pose, fill=fill)
    if pose.lid > LID_VISIBLE_FROM or pose.lid_slant:
        _draw_lid(canvas, eye=eye, pose=pose, fill=fill)


class Layout(BaseModel):
    """Where the flask sits for one frame: its bulb, its facing and the lines drawn from them."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str
    pose: Pose
    facing: Point  # ground-plane vector
    lateral: Point  # ground vector to the owl's right-hand side
    center_x: float
    center_y: float
    rest_bottom: float
    radius_x: float
    radius_y: float
    body_top: float

    @property
    def neck_top(self) -> int:
        """The row of the flask's rim.

        Returns:
            The row.
        """
        return int(self.body_top) - NECK_HEIGHT

    @property
    def surface_level(self) -> float:
        """The row of the liquid surface before sloshing.

        Returns:
            The row.
        """
        return self.center_y + 1.8 + self.pose.level

    @property
    def is_profile(self) -> bool:
        """Whether the owl faces mostly sideways.

        Returns:
            True for the east and west views.
        """
        return abs(self.facing[0]) > PROFILE_FROM

    @property
    def face_visible(self) -> bool:
        """Whether the face (not the back) shows.

        Returns:
            True when the owl faces the viewer or sideways.
        """
        return self.facing[1] > FACE_VISIBLE_FROM or math.isclose(self.facing[1], 0.0)


def _layout(*, direction: str, pose: Pose) -> Layout:
    """Place the flask for a direction and pose.

    Returns:
        The layout.
    """
    facing_x, facing_y = FACING[direction]
    rest_bottom = 28.5 + pose.body_offset_y
    radius_y = 7.5 - pose.squash
    center_y = rest_bottom - radius_y
    return Layout(
        direction=direction,
        pose=pose,
        facing=(facing_x, facing_y),
        lateral=(-facing_y, facing_x),
        center_x=16 + pose.body_offset_x,
        center_y=center_y,
        rest_bottom=rest_bottom,
        radius_x=8.6 + pose.squash * 0.6,
        radius_y=radius_y,
        body_top=center_y - radius_y,
    )


def _draw_shadow(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the ground shadow."""
    if not layout.pose.shadow:
        return
    half = SHADOW_HALF_WIDTHS[layout.pose.shadow]
    shadow: Shape = {}
    for step in range(-half, half):
        shadow[SHADOW_CENTER_X + step, SHADOW_ROW] = 's'
        if abs(step + 0.5) < half - 2:
            shadow[SHADOW_CENTER_X + step, SHADOW_ROW + 1] = 's'
    canvas.paint(shape=shadow)


def _tail_base(layout: Layout) -> Point:
    """Return where the tail coil starts.

    Returns:
        The base point.
    """
    if layout.direction == 's':
        return (layout.center_x + 3, layout.rest_bottom - 4)
    tail_vector = TAIL_VECTOR[layout.direction]
    lean = 0 if layout.direction == 'n' else (3 if tail_vector[0] < 0 else -3)
    return (layout.center_x - 1 + lean, layout.rest_bottom - 5)


def _draw_tail(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the tail coil."""
    tail_coil(
        canvas,
        base=_tail_base(layout),
        vector=TAIL_VECTOR[layout.direction],
        phase=layout.pose.tail_phase,
    )


def _wing_spec(layout: Layout, *, sign: int) -> WingSpec:
    """Work out one wing (``sign`` -1 is the screen-left one).

    Returns:
        The wing.
    """
    pose = layout.pose
    facing_x, facing_y = layout.facing
    wing_lateral = (layout.lateral[0] * sign, layout.lateral[1] * sign)
    angle = pose.wing_angle
    if sign == -1 and pose.wing_left_angle is not None:
        angle = pose.wing_left_angle
    spread = pose.wing_length * math.cos(angle)
    open_amount = clamp((angle + 1.35) / 0.5, low=0.0, high=1.0)
    sweep = (0.35 + 0.4 * open_amount * abs(facing_x)) * pose.wing_length * abs(
        math.cos(angle)
    ) + 0.1 * open_amount * pose.wing_length
    ground_x = wing_lateral[0] * spread - facing_x * sweep
    ground_y = wing_lateral[1] * spread - facing_y * sweep
    base = (
        layout.center_x
        - facing_x * 1.5
        + wing_lateral[0] * (layout.radius_x - 0.8 - 2.6 * open_amount),
        layout.center_y - 2.5 - 1.8 * open_amount + wing_lateral[1] * 3.0,
    )
    tip_y = base[1] + ground_y * 0.5 - pose.wing_length * math.sin(angle)
    near = wing_lateral[1] > WING_NEAR_FROM
    return WingSpec(
        base=base,
        tip=(base[0] + ground_x, min(tip_y, 28.0 + pose.body_offset_y)),
        in_front=(near or abs(wing_lateral[1]) < WING_NEAR_FROM) and not pose.wings_behind,
        angle=angle,
    )


def _draw_feet(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the two amber feet (or tucked-up stubs in flight)."""
    pose = layout.pose
    if pose.tuck_feet:
        for offset in TUCKED_FOOT_OFFSETS:
            foot_x = int(layout.center_x) + offset
            foot_y = int(layout.rest_bottom) - 1
            canvas.paint(shape=with_outline({(foot_x, foot_y): 'B', (foot_x + 1, foot_y): 'B'}))
        return
    for index, offset in enumerate(FOOT_OFFSETS):
        foot_x = round(layout.center_x + offset)
        foot_y = int(layout.rest_bottom) - pose.feet[index]
        toes = {
            (foot_x, foot_y): 'B',
            (foot_x + 1, foot_y): 'B',
            (foot_x + 2, foot_y): 'B',
            (foot_x - 1, foot_y + 1): 'a',
            (foot_x + 1, foot_y + 1): 'a',
            (foot_x + 3, foot_y + 1): 'a',
        }
        canvas.paint(shape=with_outline(toes))


class Glass(BaseModel):
    """The flask's glass and liquid pixels, and how wide each row is."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    cells: Shape
    half_widths: dict[int, float]


def _glass_half_widths(layout: Layout) -> dict[int, float]:
    """Return each row's half width: the bulb's ellipse, never narrower than the neck.

    Returns:
        Half width by row.
    """
    half_widths: dict[int, float] = {}
    for y in range(layout.neck_top, int(layout.rest_bottom) + 1):
        vertical = (y + 0.5 - layout.center_y) / layout.radius_y
        ellipse_half = (
            layout.radius_x * math.sqrt(max(0.0, 1.0 - vertical * vertical))
            if abs(vertical) <= 1.0
            else 0.0
        )
        half_widths[y] = max(ellipse_half, NECK_HALF_WIDTH)
    return half_widths


def _liquid_glyph(layout: Layout, *, u: float, z: float, vertical: float, at_surface: bool) -> str:
    """Shade a liquid pixel; the top row of liquid is the bright surface.

    Returns:
        The glyph.
    """
    ramp_brightness = -0.6 * u - 0.3 * vertical + 0.15 * z
    index = int((1.0 - clamp(ramp_brightness, low=-1.0, high=1.0)) / 2.0 * 5.0) - layout.pose.glow
    if at_surface:
        return 'l'
    return LIQUID_GLYPHS[max(0, min(5, index + 1))]


def _glass_glyph(layout: Layout, *, cell: Cell, half_width: float, is_edge: bool) -> str:
    """Shade one pixel of the flask: glass, or liquid under the sloshing surface.

    Returns:
        The glyph.
    """
    x, y = cell
    pose = layout.pose
    u = (x + 0.5 - layout.center_x) / (half_width or 1.0)
    z = math.sqrt(max(0.0, 1.0 - u * u))
    vertical = clamp(
        (y - layout.body_top) / (layout.rest_bottom - layout.body_top) * 2 - 1, low=-1.0, high=1.0
    )
    wave = math.sin(math.tau * pose.bubble_phase + x * 0.7) * 0.6 if pose.bubble_speed else 0.0
    surface = layout.surface_level + pose.slosh * u * 2.0 + wave * 0.7
    is_liquid = y + 0.5 >= surface and y > int(layout.body_top) + 2
    if is_liquid and not is_edge:
        return _liquid_glyph(layout, u=u, z=z, vertical=vertical, at_surface=y < surface + 1.0)
    if is_liquid:
        return 'i' if u > 0 else 'H'
    brightness = -0.7 * u * 0.9 - 0.25 * vertical + 0.25 * z - 0.2
    if is_edge:
        return 'i' if u > EDGE_SHADE_FROM else ('H' if u < -EDGE_SHADE_FROM else 'h')
    return pick(ramp='gGhHiI', brightness=brightness * 0.8 - 0.05)


def _glass_body(layout: Layout) -> Glass:
    """Build the flask: the neck and bulb as one glass body, liquid shaded in, specular streak.

    Returns:
        The glass.
    """
    half_widths = _glass_half_widths(layout)
    glass: Shape = {}
    for y, half_width in half_widths.items():
        low = int(layout.center_x - half_width - 1)
        for x in range(low, int(layout.center_x + half_width + 2)):
            if abs(x + 0.5 - layout.center_x) <= half_width:
                glass[x, y] = 'h'
    edge = {
        (x, y)
        for (x, y) in glass
        if any((x + step_x, y + step_y) not in glass for step_x, step_y in NEIGHBOR_STEPS)
    }
    for x, y in list(glass):
        glass[x, y] = _glass_glyph(
            layout, cell=(x, y), half_width=half_widths[y], is_edge=(x, y) in edge
        )
    streak_x = int(layout.center_x - layout.radius_x * 0.62)  # glass specular streak, upper left
    for y in range(int(layout.center_y - 4), int(layout.center_y)):
        if glass.get((streak_x, y), 'x') in GLASS_GLYPHS:
            glass[streak_x, y] = 'g'
    return Glass(cells=glass, half_widths=half_widths)


def _liquid_range(layout: Layout) -> Cell:
    """Return the rows between which bubbles rise.

    Returns:
        ``(bottom, top)``.
    """
    return int(layout.rest_bottom) - 2, int(layout.surface_level) + 2


def _draw_bubbles(canvas: Canvas, *, layout: Layout, glass: Glass) -> None:
    """Draw the rising bubbles in the liquid, and the cyan one."""
    pose = layout.pose
    liquid_bottom, liquid_top = _liquid_range(layout)
    for offset, start, big in BUBBLES:
        progress = (start + pose.bubble_phase * pose.bubble_speed) % 1.0
        bubble_y = int(liquid_bottom - progress * (liquid_bottom - liquid_top))
        bubble_x = int(layout.center_x + offset)
        inside = glass.cells.get((bubble_x, bubble_y), 'x') in LIQUID_GLYPHS
        if inside and abs(offset) < layout.radius_x - 2:
            canvas.put(x=bubble_x, y=bubble_y, glyph='l')
            if big:
                canvas.put(x=bubble_x + 1, y=bubble_y, glyph='L')
                canvas.put(x=bubble_x, y=bubble_y + 1, glyph='n')
    cyan_progress = (0.2 + pose.cyan_bubble_phase) % 1.0
    cyan_x = int(layout.center_x + 5 + math.sin(math.tau * cyan_progress * 2) * 1.2)
    cyan_y = int(liquid_bottom - cyan_progress * (liquid_bottom - liquid_top))
    if glass.cells.get((cyan_x, cyan_y), 'x') in LIQUID_GLYPHS:
        canvas.put(x=cyan_x, y=cyan_y, glyph='y')
        canvas.put(x=cyan_x + 1, y=cyan_y, glyph='Y')


def _draw_graduation_ticks(canvas: Canvas, *, layout: Layout, glass: Glass) -> None:
    """Draw the graduation ticks on the right of the liquid."""
    surface_row = int(layout.surface_level)
    for tick_y in (surface_row + 3, surface_row + 5):
        right_edge = layout.center_x + glass.half_widths.get(tick_y, 0)
        for tick_x in (int(right_edge - 4), int(right_edge - 3)):
            if glass.cells.get((tick_x, tick_y), 'x') in LIQUID_GLYPHS:
                canvas.put(x=tick_x, y=tick_y, glyph='N')


def _draw_neck_ring(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the copper ring around the neck (the front arc dips)."""
    ring_y = layout.neck_top + 3
    for x in range(int(layout.center_x - 4), int(layout.center_x + 4)):
        # |u| stays within 0.97: the center is a whole pixel (body_offset_x is an int)
        u = (x + 0.5 - layout.center_x) / 3.6
        y = ring_y + round(1.2 * (1 - u * u))
        canvas.put(
            x=x,
            y=y,
            glyph='c' if u < RING_LIGHT_UNTIL else ('D' if u > RING_SHADE_FROM else 'C'),
        )
        canvas.put(x=x, y=y + 1, glyph='d')
    canvas.put(x=int(layout.center_x - 4), y=ring_y, glyph=OUTLINE)
    canvas.put(x=int(layout.center_x + 3), y=ring_y, glyph=OUTLINE)


def _draw_spouts(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the ear spouts: small copper tubes, one each side of the neck."""
    pose = layout.pose
    for sign in (-1, 1):
        side_lateral = (layout.lateral[0] * sign, layout.lateral[1] * sign)
        spout_x = layout.center_x - layout.facing[0] * 1.2 + side_lateral[0] * 3.9
        spout_y = (
            layout.neck_top
            + 3
            + pose.spout_lift
            - (side_lateral[1] * 0.6)
            + (0 if side_lateral[1] <= 0 else 1)
        )
        lean = side_lateral[0] if abs(side_lateral[0]) > SPOUT_LEAN_FROM else (sign * 0.6)
        lean_sign = 1 if lean > 0 else -1
        pixel_x, pixel_y = round(spout_x), round(spout_y)
        spout: Shape = {
            (pixel_x, pixel_y + 1): 'd',
            (pixel_x, pixel_y): 'C',
            (pixel_x + lean_sign, pixel_y - 1): 'c',
            (pixel_x + lean_sign * 2, pixel_y - 2): 'C',
            (pixel_x + lean_sign * 2, pixel_y - 3): 'c',
        }
        canvas.paint(shape=with_outline(spout))


def _cork_shade(*, offset: float, half: float, row: int) -> str:
    """Shade one cork pixel: lit on the left, dark on the right, and the bottom row swapped.

    Returns:
        The glyph.
    """
    shade = 'k' if offset < -half * 0.4 else 'j' if offset > half * 0.5 else 'K'
    return CORK_BOTTOM_SHADE[shade] if row == CORK_BOTTOM_ROW else shade


def _draw_rim_and_cork(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the glass rim and the cork (the crest)."""
    rim_y = layout.neck_top
    cork_center = layout.center_x + layout.pose.tilt
    rim: Shape = {}
    for x in range(int(layout.center_x - 4), int(layout.center_x + 4)):
        rim[x, rim_y] = 'g' if x < layout.center_x else 'G'
    canvas.paint(shape=with_outline(rim))
    cork: Shape = {}
    cork_top = rim_y - 3 + layout.pose.cork_offset_y
    for row in range(CORK_ROWS):
        half = 2.5 if row == 0 else 3.3
        for x in range(int(cork_center - half - 1), int(cork_center + half + 1)):
            if abs(x + 0.5 - cork_center) <= half:
                cork[x, cork_top + row] = _cork_shade(
                    offset=x + 0.5 - cork_center, half=half, row=row
                )
    # The cork's second row reaches 3.3 either side of its whole-pixel center (tilt is an int), so
    # it always holds the speckle one pixel right of the center
    cork[int(cork_center) + 1, cork_top + 1] = 'J'
    canvas.paint(shape=with_outline(cork))


class Face(BaseModel):
    """Where the eyes sit on the front of the flask."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    eye_y: float
    half_spacing: float
    eye_radius: float


def _face(layout: Layout) -> Face:
    """Place the face from the facing direction.

    Returns:
        The face.
    """
    facing_x = layout.facing[0]
    return Face(
        center_x=layout.center_x + facing_x * 4.2,
        eye_y=layout.center_y - 2.3,
        half_spacing=4.5 * math.sqrt(max(0.15, 1.0 - 0.8 * facing_x * facing_x)),
        eye_radius=2.5,
    )


def _draw_eyes(canvas: Canvas, *, layout: Layout, face: Face) -> None:
    """Draw both eyes; the far one shrinks as the owl turns."""
    pose = layout.pose
    facing_x = layout.facing[0]
    radius = face.eye_radius
    if layout.is_profile:
        near_x = face.center_x - face.half_spacing * 0.4 - 0.5 * abs(facing_x)
        far_x = face.center_x + face.half_spacing * 1.4
        draw_eye(canvas, eye=Eye(center=(near_x, face.eye_y), radius=radius, side=-1), pose=pose)
        draw_eye(
            canvas,
            eye=Eye(center=(far_x, face.eye_y + 0.5), radius=radius - 0.9, side=1),
            pose=pose,
        )
        return
    far_shrink = 0.6 * abs(facing_x)
    left_x = face.center_x - face.half_spacing
    right_x = face.center_x + face.half_spacing
    left_radius = radius if facing_x > 0 else radius - far_shrink
    right_radius = radius - far_shrink if facing_x > 0 else radius
    draw_eye(canvas, eye=Eye(center=(left_x, face.eye_y), radius=left_radius, side=-1), pose=pose)
    draw_eye(canvas, eye=Eye(center=(right_x, face.eye_y), radius=right_radius, side=1), pose=pose)


def _draw_eyebrows(canvas: Canvas, *, layout: Layout, face: Face) -> None:
    """Draw the eyebrows: left flat, right raised and arched."""
    pose = layout.pose
    for side, raise_amount in ((-1, pose.brow_left), (1, pose.brow_right)):
        if layout.is_profile and side == -1:
            brow_x = face.center_x - face.half_spacing * 0.4 - 1.5
        elif layout.is_profile:
            brow_x = face.center_x + face.half_spacing * 1.4 - 1.0
        else:
            brow_x = face.center_x + side * face.half_spacing - 1.5
        brow_y = int(face.eye_y - face.eye_radius - 1.2) - raise_amount
        for step in range(3):
            arch = -1 if (raise_amount > 0 and step == 1) else 0
            pixel_x, pixel_y = round(brow_x) + step, brow_y + arch
            if canvas.glyph_at(x=pixel_x, y=pixel_y) != KEY:
                canvas.put(x=pixel_x, y=pixel_y, glyph=pose.brow_color)


def _draw_beak(canvas: Canvas, *, layout: Layout, face: Face) -> None:
    """Draw the amber beak: a wedge in profile, a small block from the front."""
    pose = layout.pose
    facing_x = layout.facing[0]
    beak_x = round(face.center_x + facing_x * 3.2)
    beak_y = int(face.eye_y + 3.2)
    beak: Shape
    if layout.is_profile:
        direction_sign = 1 if facing_x > 0 else -1
        start_x = beak_x - (1 if direction_sign < 0 else 0)
        beak = {
            (start_x, beak_y): 'b',
            (start_x + direction_sign, beak_y): 'b',
            (start_x + direction_sign * 2, beak_y): 'B',
            (start_x, beak_y + 1): 'B',
            (start_x + direction_sign, beak_y + 1): 'B',
            (start_x, beak_y + 2): 'a',
        }
    else:
        beak = {
            (beak_x - 1, beak_y): 'b',
            (beak_x, beak_y): 'b',
            (beak_x + 1, beak_y): 'B',
            (beak_x, beak_y + 1): 'B',
            (beak_x - 1, beak_y + 1): 'b',
            (beak_x + 1, beak_y + 1): 'B',
        }
    if pose.beak_open:
        beak[beak_x, beak_y + 1] = 'p'
        beak[beak_x, beak_y + 2] = 'B'
        beak[beak_x - 1, beak_y + 2] = 'a'
        beak[beak_x + 1, beak_y + 2] = 'a'
        if pose.beak_open > 1:
            beak[beak_x, beak_y + 3] = 'a'
    canvas.paint(shape=with_outline(beak))


def _draw_face(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the eyes, eyebrows and beak."""
    face = _face(layout)
    _draw_eyes(canvas, layout=layout, face=face)
    _draw_eyebrows(canvas, layout=layout, face=face)
    _draw_beak(canvas, layout=layout, face=face)


def _draw_back(canvas: Canvas, *, layout: Layout) -> None:
    """Draw the back: a parchment label with graduation ticks and a cyan dot, and a coiled spine."""
    facing_x = layout.facing[0]
    label_x = round(layout.center_x + facing_x * 3.0) - 3
    label_y = int(layout.center_y) - 6
    label: Shape = {}
    for step_y in range(LABEL_HEIGHT):
        for step_x in range(LABEL_WIDTH):
            glyph = (
                'k' if step_x < LABEL_LIT_COLUMNS else ('j' if step_x > LABEL_SHADE_FROM else 'K')
            )
            label[label_x + step_x, label_y + step_y] = glyph
    for step_y in (1, 3):
        for step_x in range(2, 5):
            label[label_x + step_x, label_y + step_y] = 'J'
    label[label_x + 5, label_y + 2] = 'y'
    label[label_x + 5, label_y + 3] = 'Y'
    canvas.paint(shape=with_outline(label))
    spine_x = layout.center_x + facing_x * 3.5
    for y in range(label_y + 7, int(layout.rest_bottom) - 1):
        wobble = math.sin((y - label_y) * 1.1 + layout.pose.tail_phase * math.tau) * 2.4
        x = round(spine_x + wobble)
        canvas.put(x=x, y=y, glyph='C')
        canvas.put(x=x + 1, y=y, glyph='d')
        if (y - label_y) % 3 == 0:
            canvas.put(x=x - 1, y=y, glyph='c')


def render(direction: str, pose: Pose) -> list[str]:
    """Draw the flask owl facing a direction, from the back to the front.

    Returns:
        The frame: its rows of glyphs.
    """
    layout = _layout(direction=direction, pose=pose)
    canvas = Canvas()
    _draw_shadow(canvas, layout=layout)
    # tail coil: behind the bulb when it points away from the viewer, over it otherwise
    tail_in_front = TAIL_VECTOR[direction][1] > TAIL_IN_FRONT_FROM
    if not tail_in_front:
        _draw_tail(canvas, layout=layout)
    wings = [_wing_spec(layout, sign=sign) for sign in (-1, 1)]
    for wing in wings:
        if not wing.in_front:
            draw_wing(canvas, wing=wing)
    _draw_feet(canvas, layout=layout)
    glass = _glass_body(layout)
    canvas.paint(shape=with_outline(glass.cells))
    _draw_bubbles(canvas, layout=layout, glass=glass)
    _draw_graduation_ticks(canvas, layout=layout, glass=glass)
    _draw_neck_ring(canvas, layout=layout)
    _draw_spouts(canvas, layout=layout)
    _draw_rim_and_cork(canvas, layout=layout)
    if layout.face_visible:
        _draw_face(canvas, layout=layout)
    else:
        _draw_back(canvas, layout=layout)
    for wing in wings:
        if wing.in_front:
            draw_wing(canvas, wing=wing)
    if tail_in_front:
        _draw_tail(canvas, layout=layout)
    for name, x, y in pose.stamps:
        canvas.stamp(name=name, x=x, y=y)
    return canvas.rows()
