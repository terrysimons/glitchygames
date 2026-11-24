"""Farad: palette and drawing API for the 32x32 glyph-grid owl.

Farad is the capacitance owl: a barrel-shaped owl that is a capacitor can. A dark blue printed
sleeve, a brushed-aluminum top with a scored cross vent (the crest, with four little vent tabs
that pop up when it is excited), a pale stripe of minus marks down the back, a vertical glow bar
on the chest that fills as it charges, amber owl eyes in a pale steel facial disc, brass beak and
feet, and two bent brass capacitor leads for a tail. Silver foil wings.

Everything is a function of a yaw angle. The can is one cylinder; every feature (face disc, eyes,
chest bar, back stripe, folded wings) is a texture looked up by the pixel's azimuth around the
can and its height, so the eight directions come from one code path and cannot drift apart. The
structure (Pose model, canvas, wing code, module API) follows Hertz's owl.py; the drawing is
Farad's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.owl_sprite import DIRECTIONS

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'
OUTLINE: Final = 'o'

PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (6, 8, 26, 255),  # outline and pupils
    # printed sleeve, dark to light (deep capacitor blue)
    '1': (10, 16, 48, 255),
    '2': (18, 32, 90, 255),
    '3': (28, 52, 130, 255),
    '4': (44, 80, 172, 255),
    '5': (76, 118, 208, 255),
    # facial disc (brushed steel blue)
    'a': (50, 78, 138, 255),
    'b': (84, 118, 178, 255),
    'e': (124, 160, 210, 255),
    'f': (172, 202, 238, 255),
    # brushed aluminum, dark to light
    'y': (82, 92, 112, 255),
    'Y': (130, 142, 164, 255),
    'Z': (182, 192, 208, 255),
    'w': (224, 230, 240, 255),
    'W': (252, 253, 255, 255),
    # the stripe of minus marks (pale lavender-white)
    'm': (112, 122, 170, 255),
    'l': (162, 172, 208, 255),
    'L': (208, 216, 238, 255),
    # foil wings (teal-cyan so they separate from the navy sleeve and the silver top)
    'k': (34, 84, 128, 255),
    'K': (54, 140, 188, 255),
    'n': (96, 196, 232, 255),
    'N': (170, 236, 252, 255),
    # Lucid cyan and the charge bar
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    'D': (16, 58, 96, 255),
    # eyes: amber iris
    'i': (255, 190, 60, 255),
    'I': (255, 230, 140, 255),
    'j': (200, 116, 24, 255),
    # brass beak, feet, leads
    'B': (236, 170, 56, 255),
    't': (150, 96, 22, 255),
    'T': (255, 224, 130, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    # emote props
    'H': (255, 92, 140, 255),  # heart pink
    'h': (190, 36, 96, 255),  # heart shade
    'g': (255, 184, 208, 255),  # heart highlight
    'q': (150, 214, 255, 255),  # tear light
    'Q': (64, 140, 214, 255),  # tear shade
    'r': (255, 232, 110, 255),  # sparkle, bulb glow
    'R': (255, 170, 40, 255),  # bulb shade
    's': (176, 128, 255, 255),  # confusion violet
    'S': (104, 66, 190, 255),  # confusion violet shade
    'u': (240, 60, 44, 255),  # anger red
    'U': (140, 20, 32, 255),  # anger shade
    'p': (196, 204, 220, 255),  # steam puff
    'P': (140, 150, 172, 255),  # steam puff shade
})

SLEEVE: Final = '12345'
DISC: Final = 'abef'
ALUMINUM: Final = 'yYZwW'
STRIPE: Final = 'mlL'
WING: Final = 'kKnN'

# --- can geometry (pixels) ---
CENTER_X: Final = 16.0
TOP_Y: Final = 8.0  # center of the top ellipse
RADIUS: Final = 7.5
TILT_Y: Final = 3.3  # vertical radius of the rim ellipse (camera looks down)
HEIGHT: Final = 16.0  # side height from the top rim to the bottom rim
GROOVE: Final = (9.0, 10.0)  # the bead ring that separates head from belly
BAR_TOP: Final = 10.8
BAR_CELLS: Final = 4
RIM_START: Final = 15.0
EYE_AZIMUTH: Final = 29.0
EYE_CENTER_HEIGHT: Final = 4.4
EYE_RADIUS_X: Final = 2.9
EYE_RADIUS_Y: Final = 2.95
DISC_CENTER_HEIGHT: Final = 4.4
DISC_HALF_HEIGHT: Final = 4.5
DISC_HALF_WIDTH: Final = 7.2

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'


class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY)

    def get(self, *, x: int, y: int) -> str:
        """Return the glyph at a pixel (the key outside the canvas).

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def paint(self, *, x: int, y: int, glyph: str, only_empty: bool = False) -> None:
        """Paint a pixel (with ``only_empty``, only where the canvas is still empty)."""
        if not only_empty or self.grid.get(x=x, y=y) == KEY:
            self.grid.set(x=x, y=y, glyph=glyph)

    def rows(self) -> list[str]:
        """Return the canvas as 32 strings of 32 glyphs.

        Returns:
            The rows.

        """
        return self.grid.rows()

    def line(self, *, start: Cell, end: Cell, glyph: str) -> None:
        """Paint a straight line of pixels from ``start`` to ``end``, both included."""
        start_x, start_y = start
        end_x, end_y = end
        steps = max(abs(end_x - start_x), abs(end_y - start_y), 1)
        for step in range(steps + 1):
            self.paint(
                x=round(start_x + (end_x - start_x) * step / steps),
                y=round(start_y + (end_y - start_y) * step / steps),
                glyph=glyph,
            )

    def bitmap(self, *, rows: list[str], x: int, y: int) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != CLEAR:
                    self.paint(x=x + column, y=y + row_index, glyph=glyph)

    def outline(self, *, glyph: str = OUTLINE) -> None:
        """Paint every empty pixel next to a solid one (soft glyphs are not solid)."""
        solid = {
            (x, y)
            for x, y in self.grid.cells()
            if self.grid.get(x=x, y=y) != KEY and self.grid.get(x=x, y=y) not in SOFT_GLYPHS
        }
        for x, y in self.grid.cells():
            if self.grid.get(x=x, y=y) == KEY and any(
                (x + step_x, y + step_y) in solid for step_x, step_y in NEIGHBOR_STEPS
            ):
                self.grid.set(x=x, y=y, glyph=glyph)


# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('zx')

# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------
PITCH: Final = math.radians(20.0)
_LIGHT: Final = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH: Final = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT: Final[Vector] = (
    _LIGHT[0] / _LIGHT_LENGTH,
    _LIGHT[1] / _LIGHT_LENGTH,
    _LIGHT[2] / _LIGHT_LENGTH,
)
# Lambert shading: brightness = AMBIENT + DIFFUSE * lambert, as a fraction of the ramp
AMBIENT: Final = 0.08
DIFFUSE: Final = 0.8


def world_to_view(*, vector: Vector) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space.

    Returns:
        The vector in view space.

    """
    x, y, z = vector
    return (
        x,
        y * math.cos(PITCH) - z * math.sin(PITCH),
        y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def dot(first: Vector, second: Vector) -> float:
    """Return the dot product of two vectors.

    Returns:
        The dot product.

    """
    return sum(
        first_component * second_component
        for first_component, second_component in zip(first, second, strict=True)
    )


def angle_difference(*, angle: float, reference: float) -> float:
    """Return ``angle - reference`` in degrees, wrapped to -180..180.

    Returns:
        The difference.

    """
    return (angle - reference + 180.0) % 360.0 - 180.0


def pick(*, ramp: str, brightness: float) -> str:
    """Pick a ramp glyph for brightness 0..1.

    Returns:
        The glyph.

    """
    return ramp[min(len(ramp) - 1, max(0, int(brightness * len(ramp))))]


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * len(ramp)) + shift))
    return ramp[index]


def to_cell(*, x: float, y: float) -> Cell:
    """Return the pixel holding a screen point (pixel centers sit at half coordinates).

    Returns:
        The pixel.

    """
    return round(x - 0.5), round(y - 0.5)


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0  # 0..1, fattens the can slightly
    squash: float = 0.0  # pixels the can is pressed down (negative stretches it)
    lean: float = 0.0  # pixels the top of the can shifts sideways
    head_turn: float = 0.0  # degrees the face turns away from the body yaw
    eye_mode: str = 'open'  # 'open', or anything else leaves the eyes blank for a module to stamp
    eye_lid: float = 0.0  # 0 open .. 1 closed, lid comes down from the top
    # positive covers the inner corners (angry), negative the outer (sad)
    eye_lid_slant: float = 0.0
    eye_scale: float = 1.0
    pupil: float = 1.0
    look_x: float = 0.0  # pixels the pupils glance
    look_y: float = 0.0
    beak_open: int = 0
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_angle: float = 20.0
    wing_span: float = 7.5
    wing_chord: float = 7.0
    wing_sweep: float = -1.5
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0
    shadow_offset_x: int = 0
    tuft_lift: float = 0.0  # vent tabs: pixels added to their height
    tail_phase: float = 0.0
    tail_lift: float = 0.0
    charge: float = 0.6  # 0..1, how full the chest bar is
    bar_lit: str = 'c'  # lit cell glyph ('c' cyan, 'u' red, 'H' pink)
    bar_top: str = 'C'


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
class CanShape(BaseModel):
    """Where the can stands this frame: its center column, the top's center row, its size."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    top: float
    radius: float
    height: float


def can_dimensions(pose: Pose) -> tuple[float, float]:
    """Return the can's radius and side height, swollen by breath and pressed by squash.

    Returns:
        (radius, height).

    """
    radius = RADIUS + 0.4 * pose.breath + 0.45 * max(0.0, pose.squash)
    height = HEIGHT - pose.squash + 0.3 * pose.breath
    return radius, height


# The face turns this many degrees back toward the viewer in a side view
HEAD_TURN_TOWARD_VIEWER: Final = 28.0


def head_yaw_of(yaw: float, pose: Pose) -> float:
    """The face turns about 28 degrees toward the viewer so side views still show an eye.

    Returns:
        The face's yaw in degrees.

    """
    return yaw + pose.head_turn - HEAD_TURN_TOWARD_VIEWER * math.sin(math.radians(yaw))


def lean_at(*, y: float, top: float, height: float, pose: Pose) -> float:
    """Sideways shift of a row: the top leans fully, the base not at all.

    Returns:
        The shift in pixels.

    """
    amount = max(0.0, min(1.0, 1.0 - (y - top) / (height + TILT_Y)))
    return pose.lean * amount


def eye_screen_points(pose: Pose, yaw: float = 0.0) -> list[tuple[float, float, float]]:
    """(x, y, depth) of the centers of the left and right eye on screen.

    Returns:
        The two eye centers.

    """
    radius, height = can_dimensions(pose)
    top = TOP_Y + pose.body_offset_y
    head_yaw = math.radians(head_yaw_of(yaw, pose))
    points: list[tuple[float, float, float]] = []
    for side in (-1, 1):
        azimuth = head_yaw + math.radians(side * EYE_AZIMUTH)
        y = top + EYE_CENTER_HEIGHT + TILT_Y * math.cos(azimuth)
        x = (
            CENTER_X
            + pose.body_offset_x
            + radius * math.sin(azimuth)
            + lean_at(y=y, top=top, height=height, pose=pose)
        )
        points.append((x, y, math.cos(azimuth)))
    return points


# Shadow: the first row it may cover (it may cover every row from there down to the canvas's
# last one), its center row and radii, the darker core inside this distance
SHADOW_FIRST_ROW: Final = 28
SHADOW_CENTER_X: Final = 16.0
SHADOW_CENTER_Y: Final = 30.6
SHADOW_THRESHOLD: Final = 0.05
SHADOW_CORE: Final = 0.45


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= SHADOW_THRESHOLD:
        return
    for y in range(SHADOW_FIRST_ROW, canvas.grid.high):
        for x in range(canvas.grid.low, canvas.grid.high):
            across = (x + 0.5 - center_x) / (8.6 * scale)
            upward = (y + 0.5 - SHADOW_CENTER_Y) / (1.9 * scale)
            squared = across * across + upward * upward
            if squared <= 1.0:
                canvas.paint(x=x, y=y, glyph='z' if squared < SHADOW_CORE else 'x', only_empty=True)


# A view this much sideways or less shows the feet from the front or back: a second toe
FRONT_FOOT_VIEW: Final = 0.4


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int) -> None:
    """Two brass feet. Toes point where the owl faces. Draw before the can."""
    facing = (math.sin(math.radians(yaw)), 0.0, math.cos(math.radians(yaw)))
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 3.0 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 1.0 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.paint(x=base_x, y=base_y, glyph='B')
        canvas.paint(x=base_x, y=base_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 1, glyph='T')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='t')
        if abs(facing[0]) < FRONT_FOOT_VIEW:
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x, y=base_y + 2, glyph='t')


class LeadView(BaseModel):
    """How the leads are seen this frame: the back and lateral directions, how much of each."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    back: Point  # (x, z) away from the facing direction
    lateral: Point  # (x, z) to the owl's right
    front_amount: float
    away_amount: float
    side_amount: float


# The leads: (side, length in pixels); their last part is the bright tip
LEADS: Final = ((-1, 7.0), (1, 5.0))
LEAD_TIP_FROM: Final = 0.85


def _lead_view(*, yaw: float) -> LeadView:
    """Return the directions the leads are drawn along for a facing direction.

    Returns:
        The view.

    """
    radians = math.radians(yaw)
    return LeadView(
        back=(-math.sin(radians), -math.cos(radians)),
        lateral=(math.cos(radians), -math.sin(radians)),
        front_amount=max(0.0, math.cos(radians)),
        away_amount=max(0.0, -math.cos(radians)),
        side_amount=abs(math.sin(radians)),
    )


def _lead_samples(
    *, view: LeadView, start: Point, lead: tuple[int, float], pose: Pose
) -> Iterator[tuple[Cell, float]]:
    """Yield the pixels of one lead from its root, with how far along it each is (0..1).

    Yields:
        (pixel, fraction along), a pixel once per step (it may repeat).

    """
    side, length = lead
    steps = int(length * 2)
    for step in range(steps + 1):
        along = step / steps
        wave = 1.2 * math.sin(2.0 * math.pi * (0.9 * along + pose.tail_phase)) * along
        out = length * along
        # leads reach outward along the back and fan sideways; in front views they peek out
        # at the sides of the base so they are not hidden by the can
        screen_x = (
            start[0]
            + view.back[0] * out
            + view.lateral[0] * side * (1.0 + 4.5 * (1.0 - view.side_amount)) * along
            + wave * (0.4 + view.front_amount)
        )
        screen_y = (
            start[1]
            + view.back[1] * out * math.sin(PITCH)
            + view.lateral[1] * side * 1.0 * along
            + (2.4 + 1.2 * view.front_amount) * along * along
            - pose.tail_lift * along
            + wave * view.side_amount * 0.9
        )
        yield to_cell(x=screen_x, y=screen_y), along


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, can: CanShape) -> None:
    """Two bent brass capacitor leads (a long one and a short one) trailing from the base."""
    view = _lead_view(yaw=yaw)
    for lead in LEADS:
        side = lead[0]
        start = (
            can.center_x + view.back[0] * 4.2 + view.lateral[0] * side * 2.0,
            can.top + can.height + TILT_Y * view.back[1] * 0.6 - 2.5 + 1.0 * view.away_amount,
        )
        previous: Cell | None = None
        for cell, along in _lead_samples(view=view, start=start, lead=lead, pose=pose):
            if cell != previous:
                canvas.paint(x=cell[0], y=cell[1], glyph='T' if along > LEAD_TIP_FROM else 'B')
                previous = cell


# --- wings (the lever / 3D wing code follows Hertz) ---
# Wing glyph bands across the chord (from the leading edge), and the feather tips' band
WING_LEADING_BAND: Final = 0.12
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
WING_TIP_DEPTH: Final = 0.12
WING_TIP_FROM: Final = 0.5
WING_FEATHERS: Final = 4
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
SIDE_WING_LEADING_BAND: Final = 0.14
WING_IN_FRONT_DEPTH: Final = 0.3
SIDE_VIEW: Final = 0.5
HEAD_ON_VIEW: Final = 0.3


def _spread_wing_band(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing's glyph at a fraction across its chord (cyan at feather tips).

    Returns:
        The glyph.

    """
    if chord_fraction < WING_LEADING_BAND:
        glyph = 'N'
    elif chord_fraction < WING_MIDDLE_BAND:
        glyph = 'n'
    elif chord_fraction < WING_TRAILING_BAND:
        glyph = 'K'
    else:
        glyph = 'k'
    if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
        glyph = 'C'
    return glyph


def _along(*, base: Vector, direction: Vector, distance: float) -> Vector:
    """Return ``base`` moved ``distance`` along ``direction``.

    Returns:
        The moved point.

    """
    return (
        base[0] + direction[0] * distance,
        base[1] + direction[1] * distance,
        base[2] + direction[2] * distance,
    )


def _between(*, start: Vector, end: Vector, fraction: float) -> Vector:
    """Return the point a fraction of the way from ``start`` to ``end``.

    Returns:
        The point.

    """
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
        start[2] + (end[2] - start[2]) * fraction,
    )


class WingEdges(BaseModel):
    """A spread wing's four corners in unit-sphere space: leading and trailing, root and tip."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector


def _spread_wing_edges(*, yaw: float, pose: Pose, side: int) -> WingEdges:
    """Return a spread wing's corners: the shoulder (on the can's side) to the tip.

    Returns:
        The corners.

    """
    radius, _ = can_dimensions(pose)
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = (
        lateral[0] * (radius - 0.6) + up[0] * 2.4,
        lateral[1] * (radius - 0.6) + up[1] * 2.4,
        lateral[2] * (radius - 0.6) + up[2] * 2.4,
    )
    tip_direction = (
        lateral[0] * math.cos(angle) + up[0] * math.sin(angle),
        lateral[1] * math.cos(angle) + up[1] * math.sin(angle),
        lateral[2] * math.cos(angle) + up[2] * math.sin(angle),
    )
    tip = (
        shoulder[0] + tip_direction[0] * span + facing[0] * pose.wing_sweep,
        shoulder[1] + tip_direction[1] * span + facing[1] * pose.wing_sweep,
        shoulder[2] + tip_direction[2] * span + facing[2] * pose.wing_sweep,
    )
    return WingEdges(
        leading_root=_along(base=shoulder, direction=facing, distance=1.2),
        trailing_root=_along(base=shoulder, direction=facing, distance=-chord),
        leading_tip=_along(base=tip, direction=facing, distance=0.4),
        trailing_tip=_along(base=tip, direction=facing, distance=-chord * 0.55),
    )


def _spread_wing_samples(
    *, yaw: float, pose: Pose, side: int
) -> Iterator[tuple[Vector, float, float]]:
    """Yield the points of a spread wing's sheet, up to its sawtooth trailing edge.

    Yields:
        (point in unit-sphere space, fraction across the chord, the edge's fraction there).

    """
    edges = _spread_wing_edges(yaw=yaw, pose=pose, side=side)
    span_steps = max(10, int(pose.wing_span * 3.5))
    chord_steps = max(8, int(pose.wing_chord * 3.5))
    for span_index in range(span_steps + 1):
        span_fraction = span_index / span_steps
        edge = (
            0.62 + 0.38 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SPREAD_WING_SAWTOOTH_END
            else 0.5
        )
        lead = _between(start=edges.leading_root, end=edges.leading_tip, fraction=span_fraction)
        trail = _between(start=edges.trailing_root, end=edges.trailing_tip, fraction=span_fraction)
        for chord_index in range(chord_steps + 1):
            chord_fraction = chord_index / chord_steps
            if chord_fraction <= edge:
                yield _between(start=lead, end=trail, fraction=chord_fraction), chord_fraction, edge


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A spread wing in 3D: a sheet from the shoulder to the tip with a sawtooth trailing edge."""
    for world, chord_fraction, edge in _spread_wing_samples(yaw=yaw, pose=pose, side=side):
        view_x, view_y, _ = world_to_view(vector=world)
        view_y -= chord_fraction * pose.wing_chord * 0.62
        cell = to_cell(x=center[0] + view_x, y=center[1] - view_y)
        canvas.paint(
            x=cell[0], y=cell[1], glyph=_spread_wing_band(chord_fraction=chord_fraction, edge=edge)
        )


def _side_wing_level(*, chord_fraction: float, near: bool) -> int:
    """Return a side wing's ramp level across its chord (one darker on the far wing).

    Returns:
        The index into ``WING``.

    """
    if chord_fraction < SIDE_WING_LEADING_BAND:
        level = 3
    elif chord_fraction < WING_MIDDLE_BAND:
        level = 2
    elif chord_fraction < WING_TRAILING_BAND:
        level = 1
    else:
        level = 0
    if not near:
        level = max(0, level - 1)
    return level


class SideWing(BaseModel):
    """A side-view wing in screen space: its root, axis along the span, and chord direction."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    near: bool  # the wing on the viewer's side (the far one is higher, shorter and darker)
    span: float
    chord: float
    axis: Point
    perpendicular: Point
    root: Point


def _side_wing_shape(*, yaw: float, pose: Pose, side: int, center: Point) -> SideWing:
    """Return where a side-view wing sits and which way it points.

    Returns:
        The wing.

    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0
    near = -sine * side > 0.0 or abs(sine) < HEAD_ON_VIEW
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    bias_x, bias_y = back * (math.cos(angle) + 0.4), -math.sin(angle)
    length = math.hypot(bias_x, bias_y)
    axis = (bias_x / length, bias_y / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return SideWing(
        near=near,
        span=pose.wing_span * 1.15 * (1.0 if near else 0.82),
        chord=pose.wing_chord * (1.0 if near else 0.85),
        axis=axis,
        perpendicular=perpendicular,
        root=(
            center[0] + back * 2.4 + (0.0 if near else back * 0.5),
            center[1] - 2.4 - (0.0 if near else 1.5),
        ),
    )


def _side_wing_samples(*, wing: SideWing) -> Iterator[tuple[float, float, float, float]]:
    """Yield the screen points of a side-view wing, up to its sawtooth trailing edge.

    Yields:
        (screen x, screen y, fraction across the chord, the edge's fraction there).

    """
    steps_along = max(12, int(wing.span * 4))
    steps_across = max(8, int(wing.chord * 4))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.6 + 0.4 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SIDE_WING_SAWTOOTH_END
            else 0.45
        )
        width = wing.chord * (1.0 - 0.4 * span_fraction)
        for across_index in range(steps_across + 1):
            chord_fraction = across_index / steps_across
            if chord_fraction > edge:
                continue
            x = (
                wing.root[0]
                + wing.axis[0] * wing.span * span_fraction
                + wing.perpendicular[0] * width * (chord_fraction - 0.25)
            )
            y = (
                wing.root[1]
                + wing.axis[1] * wing.span * span_fraction
                + wing.perpendicular[1] * width * (chord_fraction - 0.25)
            )
            yield x, y, chord_fraction, edge


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever."""
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    for x, y, chord_fraction, edge in _side_wing_samples(wing=wing):
        glyph = WING[_side_wing_level(chord_fraction=chord_fraction, near=wing.near)]
        if chord_fraction > edge - WING_TIP_DEPTH and chord_fraction > WING_TIP_FROM:
            glyph = 'C' if wing.near else 'n'
        cell = to_cell(x=x, y=y)
        canvas.paint(x=cell[0], y=cell[1], glyph=glyph)


def _wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """Draw one spread wing: in the screen plane from the side, in 3D otherwise."""
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW:
        _side_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)
    else:
        _spread_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, in_front: bool) -> None:
    """Spread wings that sit in front of the can (``in_front``) or behind it."""
    if pose.wings != 'spread':
        return
    for side in (-1, 1):
        depth = -math.sin(math.radians(yaw)) * side
        if (depth > WING_IN_FRONT_DEPTH) == in_front:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


# --- the can ---
class SidePoint(BaseModel):
    """A point on the can's side: its azimuth from the screen front, depth below the rim."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    azimuth: float  # degrees
    depth_below_rim: float  # pixels
    normal: Vector  # view space


class CanFrame(BaseModel):
    """What the side's texture depends on this frame: the facing, the face, the pose, the size."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    head_yaw: float
    pose: Pose
    pixels_per_degree: float
    height: float


def _can_pixels(*, can: CanShape, pose: Pose) -> Iterator[tuple[Cell, Point | SidePoint]]:
    """Yield the can's pixels: the top face's as (across, upward), the side's as a SidePoint.

    Yields:
        (pixel, its place on the top or the side).

    """
    for y in range(math.floor(can.top - TILT_Y) - 1, math.ceil(can.top + can.height + TILT_Y) + 2):
        shift = lean_at(y=y, top=can.top, height=can.height, pose=pose)
        for x in range(
            math.floor(can.center_x - can.radius) - 3, math.ceil(can.center_x + can.radius) + 4
        ):
            across = (x + 0.5 - can.center_x - shift) / can.radius
            if abs(across) > 1.0:
                continue
            azimuth = math.asin(across)
            cosine = math.cos(azimuth)
            front_rim = can.top + TILT_Y * cosine
            upward = (can.top - (y + 0.5)) / TILT_Y
            if y + 0.5 < front_rim:
                if across * across + upward * upward <= 1.0:
                    yield (x, y), (across, upward)
                continue
            depth_below_rim = y + 0.5 - front_rim
            if depth_below_rim > can.height:
                continue
            yield (
                (x, y),
                SidePoint(
                    azimuth=math.degrees(azimuth),
                    depth_below_rim=depth_below_rim,
                    normal=world_to_view(vector=(math.sin(azimuth), 0.0, cosine)),
                ),
            )


def draw_can(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, top: float) -> None:
    """The can: its aluminum top and printed side, the vent and tabs, and the beak."""
    radius, height = can_dimensions(pose)
    can = CanShape(center_x=center_x, top=top, radius=radius, height=height)
    head_yaw = head_yaw_of(yaw, pose)
    frame = CanFrame(
        yaw=yaw,
        head_yaw=head_yaw,
        pose=pose,
        pixels_per_degree=radius * math.pi / 180.0,
        height=height,
    )
    for (x, y), place in _can_pixels(can=can, pose=pose):
        if isinstance(place, SidePoint):
            glyph = side_glyph(point=place, frame=frame)
        else:
            glyph = top_glyph(across=place[0], upward=place[1])
        canvas.paint(x=x, y=y, glyph=glyph)
    draw_vent(canvas, yaw=yaw, pose=pose, center=(center_x + pose.lean * 0.9, top), radius=radius)
    draw_beak(canvas, head_yaw=head_yaw, pose=pose, can=can)


# The top's rim lip past this distance, lit where it faces the upper left; rings inside it
TOP_LIP: Final = 0.78
TOP_LIP_LIT_ACROSS: Final = 0.35
TOP_RINGS: Final = 5


def top_glyph(*, across: float, upward: float) -> str:
    """Brushed-aluminum top: concentric banding, lit from the upper left, a bright rim lip.

    Returns:
        The glyph.

    """
    distance = math.hypot(across, upward)
    brightness = 0.55 - 0.22 * across + 0.12 * upward
    if distance > TOP_LIP:
        brightness += 0.2 if (across < TOP_LIP_LIT_ACROSS or upward > 0.0) else -0.05
    elif int(distance * TOP_RINGS) % 2 == 0:
        brightness += 0.07
    return pick(ramp=ALUMINUM, brightness=brightness)


# Vent tabs: arms of the cross; resting tabs this tall; a side tab gets a second column
VENT_ARMS: Final = 4
VENT_TAB_HEIGHT: Final = 2.0
VENT_SIDE_TAB: Final = 0.5


def draw_vent(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, radius: float) -> None:
    """The scored cross vent on top, plus four tabs on the rim that pop up with tuft_lift."""
    center_x, top = center
    radians = math.radians(yaw)
    for arm in range(VENT_ARMS):
        angle = radians + arm * math.pi / 2.0
        unit_x, unit_z = math.sin(angle), math.cos(angle)
        tip_x = center_x + unit_x * radius * 0.62
        tip_y = top + unit_z * TILT_Y * 0.62
        canvas.line(start=to_cell(x=center_x, y=top), end=to_cell(x=tip_x, y=tip_y), glyph='2')
    # tabs: a small raised petal at each of the four rim points, taller on the sides
    for arm in range(VENT_ARMS):
        angle = radians + arm * math.pi / 2.0
        unit_x, unit_z = math.sin(angle), math.cos(angle)
        base_x = center_x + unit_x * radius * 0.9
        base_y = top + unit_z * TILT_Y * 0.9
        lift = max(0.0, VENT_TAB_HEIGHT + pose.tuft_lift) * (0.7 + 0.3 * abs(unit_x))
        if unit_z > 0.0 and pose.tuft_lift <= 0.0:
            continue  # resting near tabs lie flat on the top face
        count = max(1, round(lift + 0.4))
        count = max(
            1, min(count, round(base_y - 0.5) - canvas.grid.low)
        )  # never clipped by the top edge
        cell_x, cell_y = to_cell(x=base_x, y=base_y)
        outward = 1 if unit_x > 0 else -1
        for step in range(count):
            canvas.paint(x=cell_x, y=cell_y - step, glyph='W' if step == count - 1 else 'w')
            if unit_x * outward > VENT_SIDE_TAB and step < count - 1:
                canvas.paint(x=cell_x + outward, y=cell_y - step, glyph='Z')


# The beak shows when the face turns this far toward the viewer, as a front beak from the second,
# a longer wedge below the third; it sits this far below the rim
BEAK_VISIBLE: Final = 0.15
BEAK_FACING: Final = 0.7
BEAK_PROFILE: Final = 0.45
BEAK_HEIGHT: Final = 7.3


def draw_beak(canvas: Canvas, *, head_yaw: float, pose: Pose, can: CanShape) -> None:
    """The brass beak: a hooked front beak, a wedge in profile; open, it shows a dark gape."""
    azimuth = math.radians(head_yaw)
    depth = math.cos(azimuth)
    if depth < BEAK_VISIBLE:
        return
    y = can.top + BEAK_HEIGHT + TILT_Y * depth
    x = (
        can.center_x
        + can.radius * math.sin(azimuth)
        + lean_at(y=y, top=can.top, height=can.height, pose=pose)
    )
    cell_x, cell_y = math.floor(x), math.floor(y)
    if depth > BEAK_FACING:
        canvas.bitmap(rows=['TB', 'Bt', '.t'], x=cell_x - 1, y=cell_y - 1)
        for gap in range(pose.beak_open):
            canvas.bitmap(rows=['oo'], x=cell_x - 1, y=cell_y + 2 + gap)
            canvas.bitmap(rows=['Bt'], x=cell_x - 1, y=cell_y + 3 + gap)
    else:
        outward = 1 if x >= can.center_x else -1
        canvas.paint(x=cell_x, y=cell_y - 1, glyph='T')
        canvas.paint(x=cell_x + outward, y=cell_y - 1, glyph='B')
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='t')
        if depth < BEAK_PROFILE:
            canvas.paint(x=cell_x + 2 * outward, y=cell_y, glyph='t')
        for gap in range(pose.beak_open):
            canvas.paint(x=cell_x, y=cell_y + 1 + gap, glyph=OUTLINE)
            canvas.paint(x=cell_x + outward, y=cell_y + 2 + gap, glyph='B')


class EyePoint(BaseModel):
    """A side pixel inside one eye: where it is across the eye and how far below its center."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    side: int
    across: float  # -1..1 across the eye
    upward: float  # -1..1 down the eye (positive is lower)
    offset: float  # pixels across from the eye's center
    below_center: float  # pixels below the eye's center


# The lid's dark edge is this deep (as a fraction of the eye); its skin is this light on the disc
LID_EDGE: Final = 0.28
LID_SKIN: Final = 0.45
STAMP_SKIN: Final = 0.7
# The eye's dark rim past this distance; the glint at the upper left past these offsets
EYE_RIM: Final = 0.8
GLINT_FROM: Final = -0.3
GLINT_HOT: Final = -0.85
IRIS_DARK_FROM: Final = 0.5


def _eye_pixel_glyph(*, eye: EyePoint, pose: Pose) -> str:
    """Return an eye pixel's glyph: lid, rim, pupil, glint or amber iris.

    Returns:
        The glyph.

    """
    if pose.eye_mode != 'open':
        return pick(ramp=DISC, brightness=STAMP_SKIN)
    top_fraction = (eye.upward + 1.0) / 2.0
    inner = eye.side * eye.across * -1.0  # positive toward the nose
    lid = pose.eye_lid + pose.eye_lid_slant * inner
    if top_fraction < lid:
        return OUTLINE if top_fraction > lid - LID_EDGE else pick(ramp=DISC, brightness=LID_SKIN)
    pupil_x = (eye.offset - pose.look_x) / (1.05 * pose.pupil)
    pupil_y = (eye.below_center - pose.look_y) / (1.15 * pose.pupil)
    if math.hypot(eye.across, eye.upward) > EYE_RIM or math.hypot(pupil_x, pupil_y) <= 1.0:
        return OUTLINE
    if eye.across < GLINT_FROM and eye.upward < GLINT_FROM:
        return 'W' if eye.across + eye.upward < GLINT_HOT else 'I'
    return 'j' if eye.across + eye.upward > IRIS_DARK_FROM else 'i'


def eye_glyph(*, point: SidePoint, frame: CanFrame) -> str | None:
    """A glyph if the pixel is inside an eye, else None.

    Returns:
        The glyph, or None.

    """
    pose = frame.pose
    for side in (-1, 1):
        offset = (
            angle_difference(angle=point.azimuth, reference=frame.head_yaw + side * EYE_AZIMUTH)
            * frame.pixels_per_degree
        )
        radius_x, radius_y = EYE_RADIUS_X * pose.eye_scale, EYE_RADIUS_Y * pose.eye_scale
        across = offset / radius_x
        upward = (point.depth_below_rim - EYE_CENTER_HEIGHT) / radius_y
        if math.hypot(across, upward) > 1.0:
            continue
        eye = EyePoint(
            side=side,
            across=across,
            upward=upward,
            offset=offset,
            below_center=point.depth_below_rim - EYE_CENTER_HEIGHT,
        )
        return _eye_pixel_glyph(eye=eye, pose=pose)
    return None


# Side texture layers (``side_glyph``)
RIM_TOP_LIP: Final = 0.6
FACE_DISC_EXPONENT: Final = 2.6
FACE_DISC_RIM: Final = 0.72
GROOVE_DARK: Final = 0.6
GROOVE_LIP: Final = 0.8
BACK_STRIPE_HALF_WIDTH: Final = 2.3
MINUS_MARK_HALF_WIDTH: Final = 1.3
MINUS_MARK_SPACING: Final = 3
MINUS_MARK_TOP: Final = 0.5
FOLDED_WING_AZIMUTH: Final = 100.0
FOLDED_WING_HALF_WIDTH: Final = 38.0
FOLDED_WING_EDGE: Final = 5.0
FOLDED_WING_START: Final = 0.2
BAR_FRAME_HALF_WIDTH: Final = 1.95
BAR_HALF_WIDTH: Final = 1.05
BAR_FRAME_START: Final = 0.2
BAR_PARTIAL_CELL: Final = 0.2


def _rim_glyph(*, point: SidePoint, frame: CanFrame) -> str | None:
    """The crimped aluminum band at the bottom of the can.

    Returns:
        The glyph, or None above the band.

    """
    depth = point.depth_below_rim
    # (the band starts where ``height - (height - RIM_START)`` puts it, kept as first written)
    if depth < frame.height - (frame.height - RIM_START):
        return None
    return pick(
        ramp=ALUMINUM,
        brightness=0.35
        + 0.5 * max(0.0, dot(point.normal, LIGHT))
        + (0.15 if depth < RIM_START + RIM_TOP_LIP else 0.0),
    )


def _face_glyph(*, point: SidePoint, frame: CanFrame) -> str | None:
    """The eyes and the facial disc, in the head above the groove.

    Returns:
        The glyph, or None off the face.

    """
    if point.depth_below_rim >= GROOVE[0]:
        return None
    eye = eye_glyph(point=point, frame=frame)
    if eye is not None:
        return eye
    face_x = (
        angle_difference(angle=point.azimuth, reference=frame.head_yaw)
        * frame.pixels_per_degree
        / DISC_HALF_WIDTH
    )
    face_y = (point.depth_below_rim - DISC_CENTER_HEIGHT) / DISC_HALF_HEIGHT
    face_distance = abs(face_x) ** FACE_DISC_EXPONENT + abs(face_y) ** FACE_DISC_EXPONENT
    if face_distance <= 1.0:
        return shade(
            ramp=DISC, normal_view=point.normal, shift=-1 if face_distance > FACE_DISC_RIM else 0
        )
    return None


def _groove_glyph(*, point: SidePoint) -> str | None:
    """The groove ring between head and belly, and its lit lower lip.

    Returns:
        The glyph, or None off the groove.

    """
    depth = point.depth_below_rim
    if GROOVE[0] <= depth < GROOVE[1]:
        if depth < GROOVE[0] + GROOVE_DARK:
            return '1'
        return shade(ramp=SLEEVE, normal_view=point.normal, shift=-1)
    if GROOVE[1] <= depth < GROOVE[1] + GROOVE_LIP:
        return shade(ramp=SLEEVE, normal_view=point.normal, shift=1)
    return None


def _back_stripe_glyph(*, point: SidePoint, frame: CanFrame) -> str | None:
    """The stripe of minus marks down the back (head and belly).

    Returns:
        The glyph, or None off the stripe.

    """
    depth = point.depth_below_rim
    back_offset = (
        angle_difference(angle=point.azimuth, reference=frame.yaw + 180.0) * frame.pixels_per_degree
    )
    if abs(back_offset) > BACK_STRIPE_HALF_WIDTH or depth >= RIM_START:
        return None
    if (
        abs(back_offset) <= MINUS_MARK_HALF_WIDTH
        and int(depth) % MINUS_MARK_SPACING == 1
        and depth > MINUS_MARK_TOP
    ):
        return shade(ramp=SLEEVE, normal_view=point.normal, shift=-1)
    return shade(ramp=STRIPE, normal_view=point.normal)


def _folded_wing_glyph(*, point: SidePoint, frame: CanFrame) -> str | None:
    """Folded wings drape over the back and sides, narrowing toward the base.

    Returns:
        The glyph, or None off the wings.

    """
    depth = point.depth_below_rim
    if frame.pose.wings != 'folded' or depth < GROOVE[0] + FOLDED_WING_START:
        return None
    taper = (depth - GROOVE[0]) / (RIM_START - GROOVE[0] + 0.5)
    for side in (-1, 1):
        relative = abs(
            angle_difference(angle=point.azimuth, reference=frame.yaw + side * FOLDED_WING_AZIMUTH)
        )
        half_width = FOLDED_WING_HALF_WIDTH * (1.0 - 0.7 * taper**1.5)
        if relative <= half_width and taper <= 1.0:
            if relative > half_width - FOLDED_WING_EDGE:
                return shade(ramp=WING, normal_view=point.normal, shift=-1)
            return shade(
                ramp=WING, normal_view=point.normal, shift=-1 if int(depth * 1.3) % 2 == 0 else 0
            )
    return None


def _chest_bar_glyph(*, point: SidePoint, frame: CanFrame) -> str | None:
    """The chest bar: a vertical glow bar in a dark frame, filled from the bottom by the charge.

    Returns:
        The glyph, or None off the bar.

    """
    depth = point.depth_below_rim
    bar_offset = (
        angle_difference(angle=point.azimuth, reference=frame.yaw) * frame.pixels_per_degree
    )
    if not (
        abs(bar_offset) <= BAR_FRAME_HALF_WIDTH and GROOVE[1] + BAR_FRAME_START <= depth < RIM_START
    ):
        return None
    if not (abs(bar_offset) <= BAR_HALF_WIDTH and BAR_TOP <= depth < BAR_TOP + BAR_CELLS):
        return 'y'
    pose = frame.pose
    from_bottom = BAR_CELLS - 1 - int(depth - BAR_TOP)
    full_cells = int(pose.charge * BAR_CELLS + 0.01)
    if from_bottom < full_cells:
        return pose.bar_top if from_bottom == full_cells - 1 else pose.bar_lit
    if from_bottom == full_cells and pose.charge * BAR_CELLS - full_cells > BAR_PARTIAL_CELL:
        return 'd'
    return 'D'


def side_glyph(*, point: SidePoint, frame: CanFrame) -> str:
    """The sleeve texture at (azimuth, depth): everything printed on or stuck to the can.

    Returns:
        The glyph.

    """
    # each layer is a glyph or None (the next layer then decides); glyphs are never empty
    return (
        _rim_glyph(point=point, frame=frame)
        or _face_glyph(point=point, frame=frame)
        or _groove_glyph(point=point)
        or _back_stripe_glyph(point=point, frame=frame)
        or _folded_wing_glyph(point=point, frame=frame)
        or _chest_bar_glyph(point=point, frame=frame)
        or shade(ramp=SLEEVE, normal_view=point.normal)
    )


# Facing this far away from the viewer (cos yaw below it), the leads are drawn over the can
FACING_AWAY: Final = -0.2


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction`.

    With finalize=False the outline and shadow are skipped so a module can add props first.

    Returns:
        The canvas.

    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    radius, height = can_dimensions(pose)
    can = CanShape(
        center_x=CENTER_X + pose.body_offset_x,
        top=TOP_Y + pose.body_offset_y,
        radius=radius,
        height=height,
    )
    middle = (can.center_x, can.top + height * 0.5)
    facing_away = math.cos(math.radians(yaw)) < FACING_AWAY
    draw_wings(canvas, yaw=yaw, pose=pose, center=middle, in_front=False)
    if not facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, can=can)
    if pose.feet:
        draw_feet(
            canvas,
            yaw=yaw,
            pose=pose,
            center_x=can.center_x,
            bottom=round(can.top + height + TILT_Y) - 2,
        )
    draw_can(canvas, yaw=yaw, pose=pose, center_x=can.center_x, top=can.top)
    if facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, can=can)
    draw_wings(canvas, yaw=yaw, pose=pose, center=middle, in_front=True)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    draw_shadow(canvas, center_x=SHADOW_CENTER_X + pose.shadow_offset_x, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
