"""Augur's parts, palette and procedural renderer.

Augur is built from tarot-card shapes: every wing, tail and crest feather is a small rectangular
"card" (gold border, cream face or deep red back with a circuit trace). A frame is rendered from a
Pose (yaw angle, wing angles, eye symbols, extras) by painting parts in depth order, then adding a
one pixel dark outline around the whole silhouette.

Yaw model: yaw 0 faces the viewer (s), 90 faces screen right (e), 180 faces away (n), 270 faces
screen left (w). A point on the owl at owl-frame angle alpha around the vertical axis lands at
screen x = radius * sin(yaw + alpha) with depth cos(yaw + alpha), so west views are real rotations,
never mirrors, and light always comes from the upper left.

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
from mascot_demo_art.owl_sprite import DIRECTIONS, TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mascot_demo_art.owl_sprite import Frame

KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=34, height=32)
# Yaw in degrees per direction
DIRECTION_ANGLES: Final[Mapping[str, int]] = MappingProxyType(
    dict(zip(DIRECTIONS, (0, 45, 90, 135, 180, 225, 270, 315), strict=True))
)

# Each glyph's color as red, green, blue and alpha
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    KEY: (255, 0, 255, 255),
    'o': (44, 14, 38, 255),  # outline
    '1': (255, 247, 224, 255),  # cream ramp, light to dark
    '2': (240, 224, 188, 255),
    '3': (212, 186, 152, 255),
    '4': (170, 142, 122, 255),
    'g': (255, 214, 102, 255),  # gold ramp
    'G': (222, 164, 52, 255),
    'h': (150, 98, 38, 255),
    '5': (206, 56, 66, 255),  # red ramp, light to dark
    '6': (156, 34, 56, 255),
    '7': (112, 24, 50, 255),
    '8': (76, 18, 46, 255),
    't': (79, 227, 255, 255),  # Lucid cyan
    'T': (48, 150, 190, 255),  # dim trace cyan
    'b': (255, 178, 52, 255),  # beak and feet
    'B': (196, 116, 30, 255),
    'k': (26, 10, 34, 255),  # eye dark
    'z': (8, 12, 30, 110),  # ground shadow
    'L': (255, 104, 124, 255),  # heart
    'M': (204, 52, 92, 255),
    'S': (255, 238, 150, 255),  # sparkle
    'w': (120, 180, 255, 255),  # tear
    'W': (206, 232, 255, 255),
    'v': (255, 226, 92, 255),  # bulb glass
    'V': (255, 255, 206, 255),
    'u': (255, 92, 52, 255),  # anger
    'U': (255, 160, 70, 255),
})

CREAM_RAMP: Final = '1234'
RED_RAMP: Final = '5678'
# Light direction (x, y) on screen: from the upper left
LIGHT: Final = (-0.55, -0.62)
# The glyphs the outline treats as empty: the key and the ground shadow
EMPTY_GLYPHS: Final = frozenset({KEY, 'z'})
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'
# Card faces: '2' cream, '6' red (only red faces carry a circuit trace)
RED_FACE: Final = '6'

# Eye symbols: 3x3 bitmaps, 't' marks a lit pixel
SYMBOLS: Final = {
    'plus': ('.t.', 'ttt', '.t.'),
    'dot': ('...', '.t.', '...'),
    'cross': ('t.t', '.t.', 't.t'),
    'moon': ('tt.', 't..', 'tt.'),
    'hourglass': ('ttt', '.t.', 'ttt'),
    'star': ('.t.', 'ttt', 't.t'),
    'heart': ('t.t', 'ttt', '.t.'),
    'bang': ('.t.', '.t.', '...'),
    'ring': ('ttt', 't.t', 'ttt'),
    'zig': ('t..', '.t.', '..t'),
    'zag': ('..t', '.t.', 't..'),
    'spiral_a': ('tt.', '..t', '.t.'),
    'spiral_b': ('.tt', 't..', '.t.'),
    'spiral_c': ('.t.', 't..', '.tt'),
    'spiral_d': ('.t.', '..t', 'tt.'),
    'question': ('tt.', '.t.', '.t.'),
    'eye': ('.t.', 'ttt', '.t.'),
    'none': ('...', '...', '...'),
}
SYMBOL_LIT: Final = 't'
SYMBOL_CYCLE: Final = ('plus', 'star', 'moon', 'hourglass', 'cross', 'ring')

# Facing thresholds on the yaw's cosine (1 faces the viewer, -1 faces away)
BACK_FACING_COSINE: Final = -0.2
TAIL_IN_FRONT_COSINE: Final = 0.2
CHEST_PANEL_COSINE: Final = 0.02
BACK_SPINE_COSINE: Final = 0.35
FACIAL_DISC_COSINE: Final = -0.1
BEAK_HIDDEN_COSINE: Final = -0.15
WIDE_BEAK_COSINE: Final = 0.85
# Profile beak above this yaw sine (magnitude)
PROFILE_BEAK_SINE: Final = 0.75
# The far wing is painted behind the body when its depth is below this
FAR_WING_BEHIND_DEPTH: Final = -2.5
# The back spine shows once its strength exceeds this
SPINE_MINIMUM_STRENGTH: Final = 0.15
# The chest emblem needs a panel at least this wide
EMBLEM_MINIMUM_PANEL_RADIUS: Final = 2.4
# Eyes: hidden below this facing, cheeks need more than CHEEK_FACING
EYE_MINIMUM_FACING: Final = 0.12
CHEEK_FACING: Final = 0.5
EYE_HEIGHT: Final = 5
# An eye box this wide or wider shows the full 3x3 symbol and rounds its corners
FULL_SYMBOL_WIDTH: Final = 4
# An eye box this wide shows the symbol's middle column only
NARROW_SYMBOL_WIDTH: Final = 3
# An arc eye this narrow or narrower is a flat line
FLAT_ARC_WIDTH: Final = 2
# Brows on boxes wider than this get a gold lower edge when angry
GOLD_BROW_WIDTH: Final = 2
BROW_SIDE_FRACTION: Final = 0.5
# Cards narrower than this have no gold border
BORDERED_CARD_WIDTH: Final = 5
TRACED_CARD_LENGTH: Final = 5.5

type Point = tuple[float, float]
type Bitmap = tuple[str, ...]
# A bitmap stamped with its top-left at (left, top)
type Stamp = tuple[Bitmap, int, int]


class Pose(BaseModel):
    """What varies between frames: facing, body, wings, tail, crest, feet, eyes and props."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float = 0  # degrees, see the module docstring
    lift: float = 0  # vertical offset of the whole owl (negative is up)
    squash: float = 0  # added to the body's vertical radius
    head_offset_x: float = 0
    head_offset_y: float = 0
    body_offset_x: float = 0
    wing_left: float = -80  # wing angles in degrees: -90 hangs down, 90 points up
    wing_right: float = -80
    wing_back: float = 0.0  # how far the wings sweep backwards in side views
    wing_length: float = 8.0
    wing_spread: float = 16.0  # degrees between the cards of a wing
    wing_cards: int = 2
    wing_width: float = 5.6
    wing_shoulder: float = 6.0
    wing_far_offset: float = 0.0  # added to the far wing's angle
    wing_mode: Literal['red', 'cream', 'alternate', 'auto'] = 'red'  # card faces
    tail_swing: float = 0
    tail_length: float = 4.4
    tail_spread: float = 15.0
    crest_angle: float = 0
    crest_length: float = 5.2
    crest_spread: float = 38.0
    foot_left_lift: float = 0
    foot_right_lift: float = 0
    feet_tucked: bool = False
    shadow_width: float = 0  # 0 hides the ground shadow
    symbol_left: str = 'plus'
    symbol_right: str = 'plus'
    symbol_color: str = 't'
    lid: float = 0.0  # 0 open .. 1 closed
    eye_style: Literal['open', 'arc'] = 'open'
    brow: Literal['', 'angry', 'sad', 'raised'] = ''  # '': no brow
    beak_open: int = 0
    cheeks: bool = False
    chest_glow: bool = True
    extras: tuple[Stamp, ...] = ()


class Canvas:
    """A grid of glyphs over the owl's frame (a ``canvas_bounds.GlyphGrid``); off-grid writes drop.

    Shapes that scan the canvas (ellipses, polygons, the shadow) visit only its pixels; ``put``
    is the one paint that can fall outside it.
    """

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY, frame=FRAME)

    def put(self, *, x: float, y: float, glyph: str) -> None:
        """Write a glyph at the pixel nearest (x, y)."""
        self.grid.set(x=round(x), y=round(y), glyph=glyph)

    def get(self, *, x: int, y: int) -> str:
        """Return the glyph at (x, y), or the key outside the canvas.

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def polygon(self, *, points: list[Point], glyph: str) -> None:
        """Fill the pixels whose corners lie inside a polygon."""
        columns = [point[0] for point in points]
        rows = [point[1] for point in points]
        low_x, high_x, low_y, high_y = self.grid.bounds()
        for row in range(max(low_y, int(min(rows)) - 1), min(high_y, int(max(rows)) + 2)):
            for column in range(
                max(low_x, int(min(columns)) - 1), min(high_x, int(max(columns)) + 2)
            ):
                if inside_polygon(x=column, y=row, points=points):
                    self.grid.set(x=column, y=row, glyph=glyph)

    def outline(self, glyph: str = 'o') -> None:
        """Mark every empty pixel next to a filled one with the outline glyph."""
        marks: list[tuple[int, int]] = []
        for column, row in self.grid.cells():
            if self.grid.get(x=column, y=row) not in EMPTY_GLYPHS:
                continue
            for step_x, step_y in NEIGHBOR_STEPS:
                if self.get(x=column + step_x, y=row + step_y) not in EMPTY_GLYPHS:
                    marks.append((column, row))
                    break
        for column, row in marks:
            self.grid.set(x=column, y=row, glyph=glyph)

    def lines(self) -> Frame:
        """Return the canvas as strings of glyphs.

        Returns:
            The frame.

        """
        return self.grid.rows()


def inside_polygon(*, x: float, y: float, points: list[Point]) -> bool:
    """Return whether (x, y) is inside a polygon (even-odd rule).

    Returns:
        True inside.

    """
    inside = False
    count = len(points)
    for index in range(count):
        start_x, start_y = points[index]
        end_x, end_y = points[(index + 1) % count]
        if (start_y > y) != (end_y > y) and x < (end_x - start_x) * (y - start_y) / (
            end_y - start_y
        ) + start_x:
            inside = not inside
    return inside


class EllipseMask(BaseModel):
    """The pixels inside an ellipse scaled by ``limit`` (in squared normalized distance)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float
    limit: float

    def contains(self, *, column: int, row: int) -> bool:
        """Return whether a pixel is inside the mask.

        Returns:
            True inside.

        """
        return (((column - self.center_x) / self.radius_x) ** 2) + (
            ((row - self.center_y) / self.radius_y) ** 2
        ) <= self.limit


class ShadedEllipse(BaseModel):
    """A superellipse shaded down a ramp by the light, with an optional rim and mask."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float
    ramp: str
    exponent: float = 2.0
    rim: str | None = None
    rim_from: float = 0.72
    mask: EllipseMask | None = None


def paint_ellipse(canvas: Canvas, ellipse: ShadedEllipse) -> None:
    """Paint a shaded superellipse: lit from the upper left, darker towards its edge."""
    ramp = ellipse.ramp
    for column, row in canvas.grid.cells():
        normalized_x = (column - ellipse.center_x) / ellipse.radius_x
        normalized_y = (row - ellipse.center_y) / ellipse.radius_y
        radius = (
            abs(normalized_x) ** ellipse.exponent + abs(normalized_y) ** ellipse.exponent
        ) ** (1 / ellipse.exponent)
        if radius > 1.0 or (
            ellipse.mask is not None and not ellipse.mask.contains(column=column, row=row)
        ):
            continue
        if ellipse.rim is not None and radius > ellipse.rim_from:
            canvas.grid.set(x=column, y=row, glyph=ellipse.rim)
            continue
        shade = (normalized_x * LIGHT[0] + normalized_y * LIGHT[1]) * 0.5 + 0.5
        index = min(len(ramp) - 1, max(0, int((1 - shade) * len(ramp) * 0.95 + 0.25 * radius)))
        canvas.grid.set(x=column, y=row, glyph=ramp[index])


class Card(BaseModel):
    """A tarot card hinged at its base; angle 0 points straight up, positive turns clockwise."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    angle_degrees: float
    length: float
    width: float
    face: str  # '2' cream or '6' red
    trace: bool = True

    def along(self) -> Point:
        """Return the unit vector from the card's base towards its tip.

        Returns:
            (x, y).

        """
        angle = math.radians(self.angle_degrees)
        return math.sin(angle), -math.cos(angle)

    def quad(self, *, start: float, span: float, half_width: float) -> list[Point]:
        """Return the corners of a band of the card, ``start`` to ``start + span`` from its base.

        Returns:
            The four corners.

        """
        base_x, base_y = self.base
        along_x, along_y = self.along()
        across_x, across_y = -along_y, along_x
        start_x, start_y = base_x + along_x * start, base_y + along_y * start
        end_x, end_y = base_x + along_x * (start + span), base_y + along_y * (start + span)
        return [
            (start_x + across_x * half_width, start_y + across_y * half_width),
            (end_x + across_x * half_width, end_y + across_y * half_width),
            (end_x - across_x * half_width, end_y - across_y * half_width),
            (start_x - across_x * half_width, start_y - across_y * half_width),
        ]

    def point_at(self, distance: float) -> Point:
        """Return the point ``distance`` from the base along the card's middle.

        Returns:
            (x, y).

        """
        base_x, base_y = self.base
        along_x, along_y = self.along()
        return base_x + along_x * distance, base_y + along_y * distance


def draw_card(canvas: Canvas, card: Card) -> None:
    """Draw a card: gold border and face, or a bare face with a gold tip when it is narrow."""
    length, width = card.length, card.width
    if width < BORDERED_CARD_WIDTH:
        canvas.polygon(
            points=card.quad(start=-0.3, span=length + 0.3, half_width=width / 2), glyph=card.face
        )
        tip_x, tip_y = card.point_at(length - 0.2)
        canvas.put(x=tip_x, y=tip_y, glyph='g')
    else:
        canvas.polygon(
            points=card.quad(start=-0.3, span=length + 0.3, half_width=width / 2), glyph='G'
        )
        canvas.polygon(
            points=card.quad(
                start=0.8, span=max(1.0, length - 1.8), half_width=max(0.5, width / 2 - 0.95)
            ),
            glyph=card.face,
        )
    if card.face == RED_FACE and card.trace and length >= TRACED_CARD_LENGTH:
        for fraction, glyph in ((0.45, 't'), (0.7, 'T')):
            trace_x, trace_y = card.point_at(length * fraction)
            canvas.put(x=trace_x, y=trace_y, glyph=glyph)


class CardFan(BaseModel):
    """A fan of cards from one base point, one per face; the outer cards are a little shorter."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base: Point
    center_angle: float
    spread: float
    length: float
    width: float
    faces: str
    trace: bool = True


def draw_card_fan(canvas: Canvas, fan: CardFan) -> None:
    """Draw a fan's cards in order."""
    count = len(fan.faces)
    for index, face in enumerate(fan.faces):
        offset = (index - (count - 1) / 2) * fan.spread
        shrink = 1.0 - 0.07 * abs(index - (count - 1) / 2)
        draw_card(
            canvas,
            Card(
                base=fan.base,
                angle_degrees=fan.center_angle + offset,
                length=fan.length * shrink,
                width=fan.width,
                face=face,
                trace=fan.trace,
            ),
        )


def wing_faces(*, mode: str, depth_sign: int, back_facing: bool) -> str:
    """Return a wing's card faces for its mode.

    Returns:
        Three faces.

    """
    if mode == 'cream':
        return '222'
    if mode == 'alternate':
        return '262' if depth_sign > 0 else '626'
    if mode == 'auto':
        return '666' if back_facing else '222'
    return '666'


class Layout(BaseModel):
    """Where one pose puts the body and head, and which way it faces."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float  # radians
    yaw_sine: float
    yaw_cosine: float
    back_facing: bool
    center_x: float
    body_y: float
    body_radius_x: float
    body_radius_y: float
    head_x: float
    head_y: float
    head_radius: float


def layout_for(pose: Pose) -> Layout:
    """Return the body and head geometry for a pose.

    Returns:
        The layout.

    """
    yaw = math.radians(pose.yaw)
    yaw_cosine = math.cos(yaw)
    return Layout(
        yaw=yaw,
        yaw_sine=math.sin(yaw),
        yaw_cosine=yaw_cosine,
        back_facing=yaw_cosine < BACK_FACING_COSINE,
        center_x=16 + pose.body_offset_x,
        body_y=21.4 + pose.lift,
        body_radius_x=6.6,
        body_radius_y=6.4 + pose.squash,
        head_x=16 + pose.head_offset_x + pose.body_offset_x,
        head_y=13.2 + pose.lift + pose.head_offset_y + pose.squash * -0.5,
        head_radius=6.6,
    )


def draw_shadow(canvas: Canvas, pose: Pose) -> None:
    """Draw the ground shadow (none when its width is 0)."""
    if not pose.shadow_width:
        return
    for column in canvas.grid.columns():
        for row in (29, 30):
            normalized_x = (column - 16) / pose.shadow_width
            normalized_y = (row - 29.5) / 1.4
            if normalized_x * normalized_x + normalized_y * normalized_y <= 1:
                canvas.grid.set(x=column, y=row, glyph='z')


def draw_tail(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw the tail: a fan of cards pointing down, swung by the pose and the facing."""
    yaw_sine = layout.yaw_sine
    tail_back = max(0.0, -layout.yaw_cosine)
    draw_card_fan(
        canvas,
        CardFan(
            base=(
                layout.center_x - 2.5 * yaw_sine,
                layout.body_y + layout.body_radius_y - 3.6,
            ),
            center_angle=180 + pose.tail_swing + (-yaw_sine * 55),
            spread=pose.tail_spread,
            length=pose.tail_length * (0.8 + 0.25 * tail_back),
            width=5,
            faces='626' if layout.back_facing else '262',
        ),
    )


def draw_feet(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw the two feet (none when tucked for flight)."""
    if pose.feet_tucked:
        return
    for side, lift in ((1, pose.foot_left_lift), (-1, pose.foot_right_lift)):
        angle = layout.yaw + side * math.radians(30)
        x = layout.center_x + 3.6 * math.sin(angle)
        y = layout.body_y + layout.body_radius_y - 0.4 - lift
        for step in (-1, 0, 1):
            canvas.put(x=x + step, y=y, glyph='b')
        canvas.put(x=x, y=y - 1, glyph='B')


# The chest emblem: a gold diamond with a Lucid cyan heart pip, (x, y, glyph) from its center
CHEST_EMBLEM: Final = (
    (0, -2, 'G'),
    (-1, -1, 'G'),
    (1, -1, 'G'),
    (-1, 1, 'G'),
    (1, 1, 'G'),
    (0, 2, 'G'),
    (-2, 0, 'G'),
    (2, 0, 'G'),
    (0, 0, 't'),
)


def draw_body(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw the body: red, with a cream chest panel in front and a circuit spine behind."""
    center_x, body_y = layout.center_x, layout.body_y
    paint_ellipse(
        canvas,
        ShadedEllipse(
            center_x=center_x,
            center_y=body_y,
            radius_x=layout.body_radius_x,
            radius_y=layout.body_radius_y,
            ramp=RED_RAMP,
        ),
    )
    if layout.yaw_cosine > CHEST_PANEL_COSINE:
        panel_x = center_x + 4.2 * layout.yaw_sine
        panel_radius_x = max(1.2, 5.0 * layout.yaw_cosine)
        paint_ellipse(
            canvas,
            ShadedEllipse(
                center_x=panel_x,
                center_y=body_y + 0.8,
                radius_x=panel_radius_x,
                radius_y=layout.body_radius_y - 0.9,
                ramp=CREAM_RAMP,
                exponent=3.0,
                rim='G',
                rim_from=0.72,
                mask=EllipseMask(
                    center_x=center_x,
                    center_y=body_y,
                    radius_x=layout.body_radius_x,
                    radius_y=layout.body_radius_y,
                    limit=0.96,
                ),
            ),
        )
        if panel_radius_x >= EMBLEM_MINIMUM_PANEL_RADIUS and pose.chest_glow:
            for offset_x, offset_y, glyph in CHEST_EMBLEM:
                if abs(offset_x) <= panel_radius_x - 1:
                    canvas.put(x=panel_x + offset_x, y=body_y + 1.5 + offset_y, glyph=glyph)
    if layout.yaw_cosine < BACK_SPINE_COSINE:
        draw_back_spine(canvas, layout)


def draw_back_spine(canvas: Canvas, layout: Layout) -> None:
    """Draw the circuit trace down the back, its branches longer the more the owl faces away."""
    spine_x = layout.center_x - 5.6 * layout.yaw_sine
    body_y = layout.body_y
    strength = max(0.0, -layout.yaw_cosine + 0.15)
    if strength <= SPINE_MINIMUM_STRENGTH:
        return
    for offset in range(-4, 7):
        canvas.put(x=spine_x, y=body_y + offset, glyph='T')
    reach = 1 + round(3 * strength)
    for step, offset in enumerate(range(-3, 6, 3)):
        direction = 1 if step % 2 == 0 else -1
        for extent in range(1, reach + 1):
            canvas.put(x=spine_x + direction * extent, y=body_y + offset, glyph='T')
        canvas.put(x=spine_x + direction * reach, y=body_y + offset, glyph='t')
    canvas.put(x=spine_x, y=body_y - 4, glyph='t')
    canvas.put(x=spine_x, y=body_y + 6, glyph='t')


def draw_head(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw the head: red, with a cream facial disc in front or a spine trace behind."""
    head_x, head_y, head_radius = layout.head_x, layout.head_y, layout.head_radius
    yaw_sine = layout.yaw_sine
    paint_ellipse(
        canvas,
        ShadedEllipse(
            center_x=head_x,
            center_y=head_y,
            radius_x=head_radius + 0.8,
            radius_y=head_radius,
            ramp=RED_RAMP,
        ),
    )
    if layout.yaw_cosine > FACIAL_DISC_COSINE:
        paint_ellipse(
            canvas,
            ShadedEllipse(
                center_x=head_x + 3.8 * yaw_sine,
                center_y=head_y + 1.3,
                radius_x=max(1.6, 6.4 * layout.yaw_cosine + 3.4 * abs(yaw_sine)),
                radius_y=4.9,
                ramp=CREAM_RAMP,
                exponent=2.4,
                rim='G',
                rim_from=0.8,
                mask=EllipseMask(
                    center_x=head_x,
                    center_y=head_y,
                    radius_x=head_radius + 0.8,
                    radius_y=head_radius,
                    limit=0.97,
                ),
            ),
        )
    else:
        spine_x = head_x - 5.0 * yaw_sine
        for offset in range(-3, 4):
            canvas.put(x=spine_x, y=head_y + offset, glyph='T')
        canvas.put(x=spine_x - 1, y=head_y - 1, glyph='T')
        canvas.put(x=spine_x + 1, y=head_y + 1, glyph='T')
        canvas.put(x=spine_x, y=head_y - 3, glyph='t')
    draw_eyes(canvas, pose=pose, layout=layout)
    draw_beak(canvas, pose=pose, layout=layout)


def eye_center(*, layout: Layout, side: int) -> tuple[float, float]:
    """Return an eye's screen x and how directly it faces the viewer (side 1 left, -1 right).

    Returns:
        (x, facing): facing is the cosine of the eye's angle from the viewer.

    """
    angle = layout.yaw + side * math.radians(33)
    return layout.head_x + 6.2 * math.sin(angle), math.cos(angle)


class EyeBox(BaseModel):
    """Where one eye's box sits: its side, centers, leftmost column and width."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    side: int
    center_x: float
    center_y: float
    left: int
    width: int


def draw_eyes(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw both eyes: gold boxes showing a symbol (or happy arcs), then lids and brows."""
    for side, symbol_name in ((1, pose.symbol_left), (-1, pose.symbol_right)):
        eye_x, facing = eye_center(layout=layout, side=side)
        if facing < EYE_MINIMUM_FACING:
            continue
        width = max(1, round(5 * facing))
        eye = EyeBox(
            side=side,
            center_x=eye_x,
            center_y=layout.head_y + 1.2,
            left=round(eye_x - (width - 1) / 2),
            width=width,
        )
        if pose.eye_style == 'arc':
            draw_arc_eye(canvas, eye)
            continue
        draw_eye_box(canvas, pose=pose, eye=eye, symbol_name=symbol_name)
        draw_lid(canvas, pose=pose, eye=eye)
        if pose.brow:
            draw_brow(canvas, pose=pose, eye=eye, layout=layout)


def draw_arc_eye(canvas: Canvas, eye: EyeBox) -> None:
    """Draw a happy eye: a dark arc."""
    width = eye.width
    for column in range(width):
        arc = 1 if 0 < column < width - 1 or width <= FLAT_ARC_WIDTH else 2
        canvas.put(x=eye.left + column, y=eye.center_y - 1 + arc, glyph='k')


def eye_box_glyph(*, pose: Pose, symbol_name: str, width: int, column: int, row: int) -> str | None:
    """Return the glyph of one pixel of an eye box (row -2..2, column 0..width-1).

    Returns:
        The glyph, or None for a rounded-off corner.

    """
    symbol = SYMBOLS[symbol_name]
    first_or_last = column in {0, width - 1}
    edge = first_or_last or abs(row) == EYE_HEIGHT // 2
    if abs(row) == EYE_HEIGHT // 2 and first_or_last and width >= FULL_SYMBOL_WIDTH:
        return None
    if edge:
        return 'g'
    if width >= FULL_SYMBOL_WIDTH and 1 <= column <= NARROW_SYMBOL_WIDTH and abs(row) <= 1:
        return pose.symbol_color if symbol[row + 1][column - 1] == SYMBOL_LIT else 'k'
    # Only a narrow box's middle column is left here: every other pixel is an edge or a full
    # box's symbol pixel, both returned above
    if row == 0 and symbol_name != 'none':
        return pose.symbol_color
    if abs(row) == 1 and symbol[row + 1][1] == SYMBOL_LIT:
        return pose.symbol_color
    return 'k'


def draw_eye_box(canvas: Canvas, *, pose: Pose, eye: EyeBox, symbol_name: str) -> None:
    """Draw an eye's gold-edged dark box with its symbol."""
    half_height = EYE_HEIGHT // 2
    for row in range(-half_height, half_height + 1):
        for column in range(eye.width):
            glyph = eye_box_glyph(
                pose=pose, symbol_name=symbol_name, width=eye.width, column=column, row=row
            )
            if glyph is not None:
                canvas.put(x=eye.left + column, y=eye.center_y + row, glyph=glyph)


def draw_lid(canvas: Canvas, *, pose: Pose, eye: EyeBox) -> None:
    """Cover the top of an eye with a cream lid and a dark lash line under it."""
    covered = round(pose.lid * EYE_HEIGHT)
    if not covered:
        return
    for row in range(-2, -2 + covered):
        for column in range(eye.width):
            canvas.put(x=eye.left + column, y=eye.center_y + row, glyph='3')
    for column in range(eye.width):
        canvas.put(x=eye.left + column, y=eye.center_y - 2 + covered - 1, glyph='k')


def draw_brow(canvas: Canvas, *, pose: Pose, eye: EyeBox, layout: Layout) -> None:
    """Draw a brow over an eye: angry (inner end low), sad (inner end high) or raised.

    The inner end is the one towards the head's center line.
    """
    face_center_x = layout.head_x + 5 * layout.yaw_sine
    toward_center = eye.center_x < face_center_x if eye.side == 1 else eye.center_x > face_center_x
    width = eye.width
    for column in range(width):
        fraction = column / max(1, width - 1)
        near_center = (1 - fraction) if toward_center else fraction
        x = eye.left + column
        if pose.brow == 'angry':
            drop = 1 if near_center > BROW_SIDE_FRACTION else 0
            canvas.put(x=x, y=eye.center_y - 3 + drop, glyph='k')
            canvas.put(
                x=x, y=eye.center_y - 2 + drop, glyph='h' if width > GOLD_BROW_WIDTH else 'k'
            )
        elif pose.brow == 'sad':
            drop = 0 if near_center > BROW_SIDE_FRACTION else 1
            canvas.put(x=x, y=eye.center_y - 3 + drop, glyph='k')
        else:  # 'raised' (no brow, '', is never drawn: draw_head skips it)
            canvas.put(x=x, y=eye.center_y - 4, glyph='k')


def draw_beak(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw the beak: a profile hook from the side, a small wedge from the front."""
    yaw_sine, yaw_cosine = layout.yaw_sine, layout.yaw_cosine
    if yaw_cosine < BEAK_HIDDEN_COSINE:
        return
    x = layout.head_x + 6.6 * yaw_sine
    y = layout.head_y + 3.0
    if abs(yaw_sine) > PROFILE_BEAK_SINE:
        direction = 1 if yaw_sine > 0 else -1
        canvas.put(x=x + direction * 0.3, y=y, glyph='b')
        canvas.put(x=x + direction * 1.3, y=y, glyph='B')
        canvas.put(x=x + direction * 0.3, y=y + 1, glyph='B')
        if pose.beak_open:
            canvas.put(x=x + direction * 0.3, y=y + 2, glyph='k')
        return
    width = 3 if yaw_cosine > WIDE_BEAK_COSINE else 2
    left = round(x - (width - 1) / 2)
    for column in range(width):
        canvas.put(x=left + column, y=y, glyph='b')
    canvas.put(x=round(x), y=y + 1, glyph='B')
    if pose.beak_open:
        for column in range(width):
            canvas.put(x=left + column, y=y + 1, glyph='k')
        canvas.put(x=round(x), y=y + 2, glyph='B')


def draw_crest(canvas: Canvas, *, pose: Pose, layout: Layout) -> None:
    """Draw the crest: a fan of narrow cards on the crown, without traces."""
    yaw_sine = layout.yaw_sine
    draw_card_fan(
        canvas,
        CardFan(
            base=(layout.head_x - 1.2 * yaw_sine, layout.head_y - layout.head_radius + 1.2),
            center_angle=pose.crest_angle - yaw_sine * 24,
            spread=pose.crest_spread,
            length=pose.crest_length,
            width=3.0,
            faces='626' if layout.back_facing else '262',
            trace=False,
        ),
    )


def wing_depth(*, pose: Pose, layout: Layout, side: int) -> float:
    """Return a wing shoulder's depth towards the viewer (side 1 left, -1 right).

    Returns:
        The depth (positive is nearer).

    """
    return -side * pose.wing_shoulder * layout.yaw_sine


def draw_wing(canvas: Canvas, *, pose: Pose, layout: Layout, side: int, angle: float) -> None:
    """Draw one wing: a fan of cards from its shoulder, turned by the wing angle and the facing."""
    yaw_sine, yaw_cosine = layout.yaw_sine, layout.yaw_cosine
    lateral = side * pose.wing_shoulder
    depth = -lateral * yaw_sine
    back_component = pose.wing_back * math.cos(math.radians(angle)) + 0.3
    direction_x = side * math.cos(math.radians(angle)) * yaw_cosine - back_component * yaw_sine
    direction_y = -math.sin(math.radians(angle))
    faces = wing_faces(
        mode=pose.wing_mode, depth_sign=1 if depth >= 0 else -1, back_facing=layout.back_facing
    )
    draw_card_fan(
        canvas,
        CardFan(
            base=(layout.center_x + lateral * yaw_cosine, layout.body_y - 3.2),
            center_angle=math.degrees(math.atan2(direction_x, -direction_y)),
            spread=pose.wing_spread,
            length=pose.wing_length,
            width=pose.wing_width,
            faces=faces[: pose.wing_cards],
        ),
    )


def draw_cheeks(canvas: Canvas, layout: Layout) -> None:
    """Draw a pink blush under each eye that faces the viewer."""
    for side in (1, -1):
        x, facing = eye_center(layout=layout, side=side)
        if facing > CHEEK_FACING:
            canvas.put(x=x, y=layout.head_y + 4.0, glyph='L')
            canvas.put(x=x + 1, y=layout.head_y + 4.0, glyph='L')


def render(pose: Pose) -> Frame:
    """Render a pose: parts in depth order, the outline, then the props.

    Returns:
        The frame.

    """
    canvas = Canvas()
    layout = layout_for(pose)
    draw_shadow(canvas, pose)
    far_wing, near_wing = sorted((
        (wing_depth(pose=pose, layout=layout, side=1), 1, pose.wing_left),
        (wing_depth(pose=pose, layout=layout, side=-1), -1, pose.wing_right),
    ))
    far_depth, far_side, far_angle = far_wing
    far_angle += pose.wing_far_offset
    tail_in_front = layout.yaw_cosine > TAIL_IN_FRONT_COSINE
    if tail_in_front:
        draw_tail(canvas, pose=pose, layout=layout)
    if far_depth < FAR_WING_BEHIND_DEPTH:
        draw_wing(canvas, pose=pose, layout=layout, side=far_side, angle=far_angle)
    draw_body(canvas, pose=pose, layout=layout)
    draw_feet(canvas, pose=pose, layout=layout)
    if not tail_in_front:
        draw_tail(canvas, pose=pose, layout=layout)
    draw_head(canvas, pose=pose, layout=layout)
    draw_crest(canvas, pose=pose, layout=layout)
    if far_depth >= FAR_WING_BEHIND_DEPTH:
        draw_wing(canvas, pose=pose, layout=layout, side=far_side, angle=far_angle)
    draw_wing(canvas, pose=pose, layout=layout, side=near_wing[1], angle=near_wing[2])
    if pose.cheeks:
        draw_cheeks(canvas, layout)
    canvas.outline()
    for bitmap, left, top in pose.extras:
        stamp(canvas, bitmap=bitmap, left=left, top=top)
    return canvas.lines()


def stamp(canvas: Canvas, *, bitmap: Bitmap, left: int, top: int) -> None:
    """Draw a small bitmap with its top-left at (left, top); '.' leaves the canvas as it is."""
    for row, line in enumerate(bitmap):
        for column, glyph in enumerate(line):
            if glyph != CLEAR:
                canvas.put(x=left + column, y=top + row, glyph=glyph)
