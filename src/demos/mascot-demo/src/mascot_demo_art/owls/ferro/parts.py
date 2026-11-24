"""Ferro: palette and drawing API for the 32x32 glyph-grid owl.

Design: a great horned owl, the biggest and most solid of the family. Dark iron-gray feathers
with an iron-filing texture (short dashes that follow field lines), two tall horn tufts tipped
magnet red and magnet blue, a tawny facial disc with a fierce dark brow and amber eyes, a
cream, barred chest with a small Lucid-cyan horseshoe magnet, warm gunmetal wings and a barred
fan tail. Loose iron filings hover around the head and a steel bolt sticks to one shoulder.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left and every part (disc, eyes, beak, horns, wings, markings) is placed on the sphere
by angle, so the eight directions come from one code path and cannot drift apart. The structure
follows Hertz's parts module (same sheet format and pose model, itself from Nixie's); the
drawing is Ferro's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.canvas_bounds import GlyphGrid

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY = '@'

# glyph: (red, green, blue, alpha). Iron gray body, tawny face, amber eyes, red and blue poles.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (8, 8, 12, 255),  # outline
    # feather ramp, dark to light (cool iron gray)
    '1': (20, 22, 30, 255),
    '2': (38, 42, 54, 255),
    '3': (62, 68, 82, 255),
    '4': (94, 102, 118, 255),
    '5': (138, 148, 164, 255),
    # eye ring and facial disc (tawny): ring, rim, mid, lit
    '6': (22, 14, 12, 255),
    '7': (112, 66, 40, 255),
    '8': (192, 130, 78, 255),
    '9': (234, 188, 124, 255),
    # chest and belly ramp, dark to light (cream with tan)
    'a': (118, 92, 66, 255),
    'b': (170, 138, 100, 255),
    'e': (216, 192, 152, 255),
    'f': (244, 230, 200, 255),
    # wing ramp (warm gunmetal, so wings separate from the cool body)
    'k': (42, 34, 40, 255),
    'K': (74, 62, 68, 255),
    'n': (126, 108, 98, 255),
    'N': (184, 164, 140, 255),
    # small highlights
    'g': (196, 206, 224, 255),  # pale steel (filings, tears)
    'G': (246, 248, 255, 255),  # specular
    'h': (110, 134, 170, 255),  # cool rim
    # steel (bolt, bulb base)
    'y': (176, 182, 194, 255),
    'Y': (96, 100, 114, 255),
    'Z': (236, 238, 244, 255),
    # eyes: iris amber, iris deep, glint, pupil; S pale feather tip
    'O': (255, 200, 52, 255),
    'P': (232, 138, 22, 255),
    'Q': (255, 244, 176, 255),
    'R': (14, 8, 8, 255),
    'S': (206, 192, 164, 255),
    # field glow around the outline
    'H': (150, 180, 230, 56),
    'I': (150, 180, 230, 26),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak (dark horn gray)
    'B': (150, 144, 134, 255),
    't': (78, 72, 70, 255),
    # magnet poles: red (north) and blue (south), light and dark
    'D': (236, 52, 48, 255),
    'E': (140, 22, 32, 255),
    'F': (64, 120, 255, 255),
    'j': (26, 52, 168, 255),
    # ground shadow
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('HIzx')

EYE_AZIMUTH = 36.0  # degrees either side of the head's facing direction
EYE_HALF_WIDTH = 15.0  # degrees of azimuth
EYE_HALF_HEIGHT = 21.0  # degrees of elevation
FEATHER = '12345'
FACE_DISC = '789'
BELLY = 'abef'
WING = 'kKnN'
# Stamped eye bitmaps use O (pupil), P (deep iris) and Q (glint) as role letters; they are
# translated to these palette glyphs. Every other glyph is a literal palette color.
EYE_ROLES = {'O': 'R', 'P': 'P', 'Q': 'Q'}

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

NEIGHBOR_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))
# Halo strengths: below the first nothing is drawn; from the second the near ring is drawn and a
# far ring outside it
HALO_THRESHOLD: Final = 0.05
HALO_NEAR_RING: Final = 0.5


# --------------------------------------------------------------------------------------
# Canvas
# --------------------------------------------------------------------------------------
class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        """Start with every pixel the transparency key."""
        self.grid = GlyphGrid(fill=KEY)
        self.head_anchor = (
            16.0,
            12.8,
        )  # where draw_owl put the head; finalize_canvas hangs the filings on it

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

    def bitmap(self, *, rows: list[str], x: int, y: int, clip: set[Cell] | None = None) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.' and (clip is None or (x + column, y + row_index) in clip):
                    self.paint(x=x + column, y=y + row_index, glyph=glyph)

    def outline(self, *, glyph: str = 'o') -> None:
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

    def halo(self, *, strength: float, near: str = 'H', far: str = 'I') -> None:
        """Soft glow rings around the outline. strength 0..1: 0 none, 0.5 near ring, 1 both."""
        if strength <= HALO_THRESHOLD:
            return
        outline_cells = [(x, y) for x, y in self.grid.cells() if self.grid.get(x=x, y=y) == 'o']
        ring_near: list[Cell] = []
        for x, y in outline_cells:
            for step_x, step_y in NEIGHBOR_STEPS:
                if self.get(x=x + step_x, y=y + step_y) == KEY:
                    ring_near.append((x + step_x, y + step_y))
        for x, y in ring_near:
            self.paint(x=x, y=y, glyph=far if strength < HALO_NEAR_RING else near, only_empty=True)
        if strength >= HALO_NEAR_RING:
            for x, y in set(ring_near):
                for step_x, step_y in NEIGHBOR_STEPS:
                    self.paint(x=x + step_x, y=y + step_y, glyph=far, only_empty=True)


# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------
PITCH = math.radians(20.0)
_LIGHT = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT: Vector = (
    _LIGHT[0] / _LIGHT_LENGTH,
    _LIGHT[1] / _LIGHT_LENGTH,
    _LIGHT[2] / _LIGHT_LENGTH,
)


def direction_vector(*, azimuth_degrees: float, elevation_degrees: float) -> Vector:
    """World unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up.

    Returns:
        The vector.

    """
    azimuth = math.radians(azimuth_degrees)
    elevation = math.radians(elevation_degrees)
    return (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )


def world_to_view(*, vector: Vector) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space.

    Returns:
        The vector in view space.

    """
    x, y, z = vector
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(*, vector: Vector) -> Vector:
    """Undo the camera pitch: a view-space vector back in world space.

    Returns:
        The vector in world space.

    """
    x, y, z = vector
    return (
        x,
        y * math.cos(PITCH) + z * math.sin(PITCH),
        -y * math.sin(PITCH) + z * math.cos(PITCH),
    )


def dot(first: Vector, second: Vector) -> float:
    """Return the dot product of two vectors.

    Returns:
        The dot product.

    """
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((0.08 + 0.8 * lambert) * len(ramp)) + shift))
    return ramp[index]


def ellipsoid_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front.

    Yields:
        Each pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))


def project(*, point: Vector, center: Point, radius_x: float, radius_y: float) -> Vector:
    """World point (unit-sphere space) to screen (x, y) plus view depth.

    Returns:
        The screen x, the screen y and the view depth.

    """
    center_x, center_y = center
    view_x, view_y, view_z = world_to_view(vector=point)
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(*, angle: float, reference: float) -> float:
    """Return the signed difference of two angles in degrees, in -180..180.

    Returns:
        The difference.

    """
    return (angle - reference + 180.0) % 360.0 - 180.0


# --------------------------------------------------------------------------------------
# Eye shapes drawn on the amber iris (3 wide, 5 tall, centered). O pupil, P deep iris, Q glint.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: dict[str, list[str]] = {
    'open': ['...', 'QOO', 'OOO', '.OO', '...'],  # round pupil with a glint
    'wide': ['QOO', 'OOO', 'OOO', 'OOO', '...'],  # large pupil
    'dot': ['...', '...', '.O.', '...', '...'],  # a startled pinprick
    'bar': ['...', '...', 'OOO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],  # a closed eye
    'plus': ['...', '.O.', 'OOO', '.O.', '...'],
    'x': ['O.O', '.O.', '.O.', '.O.', 'O.O'],
    'caret': ['...', '.O.', 'O.O', '...', '...'],
    'arc_up': ['...', '.O.', 'O.O', '...', '...'],
    'arc_down': ['...', '...', 'O.O', '.O.', '...'],
    'bang': ['.O.', '.O.', '.O.', '...', '.O.'],
    'question': ['OOO', '..O', '.O.', '...', '.O.'],
    'spiral': ['OOO', 'O.O', 'OO.', 'O..', 'OOO'],
    'star': ['.O.', 'OQO', '.O.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
    'heart': ['...', 'O.O', 'OOO', '.O.', '...'],
}


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: int = 0
    body_offset_y: int = 0
    breath: float = 0.0  # 0..1, fattens the body slightly
    head_offset_x: int = 0  # head offset from its neutral spot over the body
    head_offset_y: int = 0
    head_turn: float = 0.0  # degrees the head turns away from the body yaw
    head_nod: float = 0.0  # degrees of pitch added to eye/beak elevation
    eye_left: str = 'open'  # an EYE_GLYPHS name, or '' for a blank iris
    eye_right: str = 'open'
    eye_phase: float = 0.0  # unused by Ferro's eyes; kept so modules share Pose with the family
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the eyes glance
    eye_look_elevation: float = 0.0
    brow: int = 0  # 0 neutral, 1 lowered (angry), -1 raised (sad: inner ends up)
    beak_open: int = 0  # pixels of lower beak shown
    wings: str = 'folded'  # 'folded', 'spread' or 'none'
    wing_angle: float = 20.0  # spread wings: degrees above horizontal (negative = down)
    wing_span: float = 10.0  # spread wings: length in pixels
    wing_chord: float = 7.0
    wing_sweep: float = -1.5  # tip offset along the facing direction (pixels; negative trails)
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    left_foot_step: float = 0.0  # foot offset along the facing direction (pixels)
    right_foot_step: float = 0.0
    feet: bool = True
    shadow: float = 1.0  # 0 none .. 1 full; smaller shadows read as height
    shadow_offset_x: int = 0
    glow: float = 0.6  # outer field glow strength 0..1
    gem: float = 0.7  # chest magnet brightness 0..1
    tuft_lift: float = 0.0  # horns: pixels added to the horn height (negative lowers)
    tail_phase: float = 0.0  # the tail sways and the filings drift with this (0..1 is one cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    tail_sway: float = 1.3  # tail sway amplitude in pixels


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER = (16.0, 21.4)
BODY_RADII = (6.8, 5.6)
HEAD_CENTER = (16.0, 12.8)
HEAD_RADII = (9.0, 6.2)
HORN_HEIGHT = 6.4
RED_SIDE = 1  # the owl's side (as seen when it faces the viewer: screen right) with the red pole

# Thresholds the parts compare against (all named so no bare number sits in a comparison)
SHADOW_MINIMUM_SCALE: Final = 0.05  # a shadow scaled down to this or less is not drawn
SHADOW_CORE_DEPTH: Final = 0.55  # view depth above which the shadow is its dark core
FRONT_OR_BACK_VIEW: Final = 0.4  # |sin yaw| below this: toes show a second toe
TAIL_TIP_START: Final = 0.93  # fraction of the tail's length where the pale tip starts
BOLT_MINIMUM_DEPTH: Final = 0.25  # the bolt hides behind the shoulder below this view depth
BACK_START_ANGLE: Final = 118.0  # degrees from the facing direction where the back starts
BACK_FLOOR_ELEVATION: Final = -50.0  # the back's pale bars stop below this elevation
SPINE_TOLERANCE: Final = 8.0  # degrees either side of straight behind: the dark spine
BELLY_ARC: Final = math.cos(math.radians(54))  # the belly covers this arc around the front
WING_TOP_ELEVATION: Final = 52.0  # the folded wing ends here
WING_FEATHER_LINES_BELOW: Final = 20.0  # feather lines are drawn below this elevation
WING_TIP_ELEVATION: Final = -34.0  # below this the wing is pale tipped
WING_PALEST_ELEVATION: Final = -48.0  # below this the wing tip is its palest
WING_COVERT_FLOOR: Final = -30.0  # pale covert spots stay above this
MAGNET_MINIMUM_DEPTH: Final = 0.45  # the chest magnet is hidden below this view depth
MAGNET_DIM_GEM: Final = 0.35  # a gem brightness above this is the bright cyan
MAGNET_BRIGHT_GEM: Final = 0.7  # above this the peak is its brightest
MAGNET_FRONT_DEPTH: Final = 0.8  # at or above this depth the whole horseshoe is drawn
SPREAD_WING_EDGE_END: Final = 0.96  # span fraction where the sawtooth edge ends
SPREAD_WING_ROOT_BAND: Final = 0.12  # chord fractions where the wing's color bands change
SPREAD_WING_LEADING_BAND: Final = 0.45
SPREAD_WING_MIDDLE_BAND: Final = 0.78
WING_TIP_MINIMUM_CHORD: Final = 0.5  # pale feather tips only on the trailing half
SIDE_WING_EDGE_END: Final = 0.95
SIDE_WING_ROOT_BAND: Final = 0.14
SIDE_WING_LEADING_BAND: Final = 0.45
SIDE_WING_MIDDLE_BAND: Final = 0.78
SIDE_WING_NEAR_SINE: Final = 0.3  # |sin yaw| below this: both wings count as near
SIDE_VIEW_SINE: Final = 0.5  # |sin yaw| above this: a wing is drawn as a lever (side view)
WING_FRONT_DEPTH: Final = 0.3  # a spread wing deeper than this is drawn in front of the body
HORN_POLE_START: Final = 0.5  # fraction of a horn's height where the pole color starts
NAPE_ANGLE: Final = 120.0  # degrees from the facing direction where the nape collar starts
NAPE_BOTTOM_ELEVATION: Final = -34.0
NAPE_TOP_ELEVATION: Final = -4.0
FACE_DISC_LIMIT: Final = 90.0  # the facial disc spans this many degrees either side
FACE_DISC_RIM: Final = 0.85  # disc values above this are the dark rim
BIB_ANGLE: Final = 30.0  # the cream throat bib spans this many degrees either side
BIB_ELEVATION: Final = -26.0  # and sits below this elevation
EYE_SOCKET_ANGLE: Final = 100.0  # eyes sit within this many degrees of the facing direction
EYE_DEEP_IRIS_OFFSET: Final = 4.0  # degrees above the eye's center where the iris is deep
EYE_RING_DISTANCE: Final = 1.9  # socket distance where the dark ring ends
EYE_MINIMUM_DEPTH: Final = 0.3  # an eye on the far side of the head is not drawn
RIM_DEPTH: Final = 0.42  # view depth below which a feather is on the head's rim
RIM_SHADOW_DEPTH: Final = 0.3
RIM_SHADOW_ACROSS: Final = 0.3
RIM_SHADOW_UPWARD: Final = -0.1
RIM_LIGHT_DOT: Final = 0.62
RIM_LIGHT_UPWARD: Final = 0.15
BROW_RIDGE_DISTANCE: Final = 1.5  # a lowered brow gets a ridge this far toward the beak
BEAK_MINIMUM_DEPTH: Final = 0.15
BEAK_FRONT_DEPTH: Final = 0.7  # at or above this depth the beak is seen head on
BEAK_PROFILE_DEPTH: Final = 0.45  # below this depth the beak shows its hooked tip
FACING_AWAY_COSINE: Final = -0.2  # cos(yaw) below this: the owl faces away
FILING_FREE_GLYPHS: Final = frozenset({KEY, 'H', 'I', 'z', 'x'})


def filing_cell(*, x: int, y: int, origin: Cell, period: int = 3) -> bool:
    """Return whether a pixel is an iron-filing dash: short bits of arcs like field lines.

    Returns:
        True on a dash.

    """
    origin_x, origin_y = origin
    column = x - origin_x
    arc = round(2.0 * math.cos(column * 0.42))
    return ((y - origin_y) + arc) % period == 0 and (column + (y - origin_y)) % 3 != 0


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    """Soft two-ring ground shadow in the last rows. Paints empty pixels only."""
    if scale <= SHADOW_MINIMUM_SCALE:
        return
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, 30.8), radius_x=8.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE_DEPTH else 'x', only_empty=True)


def draw_feet(canvas: Canvas, *, yaw: float, pose: Pose, center_x: float, bottom: int = 27) -> None:
    """Two feathered tan legs with pale talons. Toes point where the owl faces.

    Draw before the body.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.8 * side + facing[0] * step
        foot_y = bottom + 0.4 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        for offset in (-1, 0, 1):  # a wide feathered leg
            canvas.paint(x=base_x + offset, y=base_y, glyph='8')
            canvas.paint(x=base_x + offset, y=base_y + 1, glyph='9' if offset <= 0 else '8')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 3, glyph='t')
        if abs(facing[0]) < FRONT_OR_BACK_VIEW:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y + 2, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 2, glyph='B')


class TailShape(BaseModel):
    """Where a tail starts, how it runs and how long it is, for one facing direction."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base_x: float
    base_y: float
    travel: Point
    ripple: Point
    length: float
    back_amount: float
    front_view: float


def _tail_shape(*, yaw: float, center_x: float, center_y: float) -> TailShape:
    """Return the tail's geometry for a facing direction.

    Returns:
        The tail's shape.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    back_amount = max(0.0, -facing[2])
    return TailShape(
        base_x=center_x - facing[0] * 2.6,
        base_y=center_y + 2.4 + 1.0 * side_view + (0.8 if facing[2] >= 0 else -1.0 * back_amount),
        travel=(-facing[0] * 0.95, 0.75 + 0.25 * front_view),
        ripple=(front_view, side_view),
        length=4.4 + 3.6 * side_view + 3.0 * back_amount * front_view,
        back_amount=back_amount,
        front_view=front_view,
    )


def _tail_samples(*, shape: TailShape, pose: Pose) -> Iterator[tuple[int, int, str]]:
    """Yield the tail's pixels (x, y, glyph), from the body outward.

    Yields:
        Each pixel and its glyph.

    """
    steps = int(shape.length * 2)
    for step in range(steps + 1):
        along = step / steps
        sway = pose.tail_sway * math.sin(2.0 * math.pi * pose.tail_phase) * along
        half_width = (1.5 + 0.9 * along) + (
            1.6 + 0.6 * along
        ) * shape.back_amount * shape.front_view
        center_along_x = (
            shape.base_x + shape.travel[0] * shape.length * along + shape.ripple[0] * sway
        )
        center_along_y = (
            shape.base_y
            + shape.travel[1] * shape.length * along
            + shape.ripple[1] * sway
            - pose.tail_lift * along
        )
        glyph = '2' if int(along * shape.length / 1.6) % 2 == 0 else 'N'
        if along > TAIL_TIP_START:
            glyph = 'S'
        reach = int(half_width)
        for offset in range(-reach, reach + 1):
            x = center_along_x + shape.ripple[0] * offset
            y = center_along_y + shape.ripple[1] * offset
            # floor: round() would collide on halves
            yield math.floor(x), math.floor(y), '1' if abs(offset) >= reach else glyph


def draw_tail(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A barred fan tail trailing away from the facing direction, with a pale tip.

    pose.tail_phase sways it. From behind it hangs below the body as a clear fan of dark and
    tan bars; from the side it streams back and down.
    """
    center_x, center_y = center
    shape = _tail_shape(yaw=yaw, center_x=center_x, center_y=center_y)
    for x, y, glyph in _tail_samples(shape=shape, pose=pose):
        canvas.paint(x=x, y=y, glyph=glyph)


def draw_bolt(canvas: Canvas, *, yaw: float, center: Point) -> None:
    """A little steel hex nut stuck to the owl's shoulder (fixed to the body: it turns with it)."""
    center_x, center_y = center
    direction = direction_vector(azimuth_degrees=yaw + 62.0, elevation_degrees=22.0)
    screen_x, screen_y, depth = project(
        point=direction, center=(center_x, center_y), radius_x=BODY_RADII[0], radius_y=BODY_RADII[1]
    )
    if depth < BOLT_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    canvas.paint(x=cell_x, y=cell_y, glyph='Z')
    canvas.paint(x=cell_x + 1, y=cell_y, glyph='y')
    canvas.paint(x=cell_x, y=cell_y + 1, glyph='y')
    canvas.paint(x=cell_x + 1, y=cell_y + 1, glyph='Y')


def _back_glyph(*, cell: Cell, normal: Vector, glyph: str, angles: Point) -> str:
    """Return a back pixel's glyph: pale mantle bars and a dark spine so it reads from behind.

    ``angles`` is the pixel's azimuth and the owl's yaw.

    Returns:
        The glyph.

    """
    x, y = cell
    azimuth, yaw = angles
    if (x * 5 + y * 3) % 7 == 0:
        glyph = 'N'  # tawny mottling on the back
    if abs(angle_difference(angle=azimuth, reference=yaw + 180.0)) < SPINE_TOLERANCE:
        glyph = shade(ramp=FEATHER, normal_view=normal, shift=-2)  # a dark spine
    return glyph


def _folded_wing_glyph(
    *, cell: Cell, normal: Vector, angles: Point, wing_center: float, glyph: str
) -> str:
    """Return a pixel's glyph under one folded wing (the glyph it had, off the wing).

    ``angles`` is the pixel's azimuth and elevation.

    Returns:
        The glyph.

    """
    x, y = cell
    azimuth, elevation = angles
    taper = (elevation + 64.0) / 118.0
    if (
        taper > 0.0
        and abs(angle_difference(angle=azimuth, reference=wing_center)) <= 50.0 * math.sqrt(taper)
        and elevation < WING_TOP_ELEVATION
    ):
        feather_line = (
            int((elevation + 64.0) / 10.0) % 2 == 0 and elevation < WING_FEATHER_LINES_BELOW
        )
        glyph = shade(ramp=WING, normal_view=normal, shift=-1 if feather_line else 0)
        if elevation < WING_TIP_ELEVATION and (x + y) % 2 == 0:
            glyph = 'S' if elevation < WING_PALEST_ELEVATION else 'N'
        elif (x * 3 + y * 5) % 11 == 0 and elevation > WING_COVERT_FLOOR:
            glyph = 'N'  # pale covert spots
    return glyph


def _body_glyph(*, cell: Cell, normal: Vector, yaw: float, origin: Cell, folded: bool) -> str:
    """Return a torso pixel's glyph: iron feathers, back markings, cream chest, folded wings.

    Returns:
        The glyph.

    """
    x, y = cell
    world = view_to_world(vector=normal)
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    filings = 1 if filing_cell(x=x, y=y, origin=(origin[0], origin[1])) else 0
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=filings)
    relative = angle_difference(angle=azimuth, reference=yaw)
    if abs(relative) > BACK_START_ANGLE and elevation > BACK_FLOOR_ELEVATION:
        glyph = _back_glyph(cell=cell, normal=normal, glyph=glyph, angles=(azimuth, yaw))
    if dot(world, direction_vector(azimuth_degrees=yaw, elevation_degrees=-6)) > BELLY_ARC:
        barred = -1 if (y - origin[1]) % 3 == 0 else 0
        glyph = shade(ramp=BELLY, normal_view=normal, shift=barred)
    if folded:
        for wing_center in (yaw + 114.0, yaw - 114.0):
            glyph = _folded_wing_glyph(
                cell=cell,
                normal=normal,
                angles=(azimuth, elevation),
                wing_center=wing_center,
                glyph=glyph,
            )
    return glyph


def draw_body(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """The torso: filing-textured iron feathers, barred cream chest, folded wings, back markings."""
    center_x, center_y = center
    radius_x = BODY_RADII[0] + 0.4 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    origin = (round(center_x), round(center_y))
    for x, y, normal in ellipsoid_pixels(
        center=(center_x, center_y), radius_x=radius_x, radius_y=radius_y
    ):
        glyph = _body_glyph(
            cell=(x, y), normal=normal, yaw=yaw, origin=origin, folded=pose.wings == 'folded'
        )
        canvas.paint(x=x, y=y, glyph=glyph)
    # a ragged hem along the bottom edge
    bottom = round(center_y + radius_y) - 1
    for column in range(round(center_x - radius_x) + 1, round(center_x + radius_x)):
        if (column - origin[0]) % 2 == 0:
            canvas.paint(x=column, y=bottom + 1, glyph='2')
    draw_bolt(canvas, yaw=yaw, center=(center_x, center_y))
    draw_chest_magnet(canvas, yaw=yaw, pose=pose, center=(center_x, center_y))


def draw_chest_magnet(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """A small horseshoe magnet in Lucid cyan on the chest, with red and blue pole tips."""
    center_x, center_y = center
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-2)
    screen_x, screen_y, depth = project(
        point=direction,
        center=(center_x, center_y + 0.6),
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < MAGNET_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > MAGNET_DIM_GEM else 'd'
    peak = 'C' if bright > MAGNET_BRIGHT_GEM else body
    if depth < MAGNET_FRONT_DEPTH:
        canvas.paint(x=cell_x - 1, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y + 1, glyph=peak)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph=body)
    else:
        red_left = -RED_SIDE
        canvas.paint(x=cell_x + 2 * red_left, y=cell_y - 1, glyph='D')
        canvas.paint(x=cell_x - 2 * red_left, y=cell_y - 1, glyph='F')
        for offset, rise in ((-2, 0), (-1, 1), (0, 1), (1, 1), (2, 0)):
            canvas.paint(
                x=cell_x + offset,
                y=cell_y + rise,
                glyph=peak if rise == 1 and offset == 0 else body,
            )


def _along(*, base: Vector, direction: Vector, distance: float) -> Vector:
    """Return the point ``distance`` from ``base`` along ``direction`` (per component)."""
    return (
        base[0] + direction[0] * distance,
        base[1] + direction[1] * distance,
        base[2] + direction[2] * distance,
    )


def _between(*, start: Vector, end: Vector, fraction: float) -> Vector:
    """Return the point ``fraction`` of the way from ``start`` to ``end`` (per component)."""
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
        start[2] + (end[2] - start[2]) * fraction,
    )


class WingEdges(BaseModel):
    """A spread wing's four corners in world space, and its span and chord."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector
    span: float
    chord: float


def _spread_wing_edges(*, yaw: float, pose: Pose, side: int) -> WingEdges:
    """Return a spread wing's corners for a facing direction and a side.

    Returns:
        The wing's edges.

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord * 1.4
    shoulder = (
        lateral[0] * 4.0 + up[0] * 2.4,
        lateral[1] * 4.0 + up[1] * 2.4,
        lateral[2] * 4.0 + up[2] * 2.4,
    )
    tip_direction = (
        lateral[0] * math.cos(angle) + up[0] * math.sin(angle),
        lateral[1] * math.cos(angle) + up[1] * math.sin(angle),
        lateral[2] * math.cos(angle) + up[2] * math.sin(angle),
    )
    tip = _along(
        base=_along(base=shoulder, direction=tip_direction, distance=span),
        direction=facing,
        distance=pose.wing_sweep,
    )
    return WingEdges(
        leading_root=_along(base=shoulder, direction=facing, distance=1.2),
        trailing_root=_along(base=shoulder, direction=facing, distance=-chord),
        leading_tip=_along(base=tip, direction=facing, distance=0.4),
        trailing_tip=_along(base=tip, direction=facing, distance=-chord * 0.55),
        span=span,
        chord=chord,
    )


def _spread_wing_glyph(*, chord_fraction: float, edge: float) -> str:
    """Return a spread wing pixel's glyph: color bands along the chord, pale feather tips.

    Returns:
        The glyph.

    """
    if chord_fraction < SPREAD_WING_ROOT_BAND:
        glyph = 'N'
    elif chord_fraction < SPREAD_WING_LEADING_BAND:
        glyph = 'n'
    elif chord_fraction < SPREAD_WING_MIDDLE_BAND:
        glyph = 'K'
    else:
        glyph = 'k'
    if chord_fraction > edge - 0.12 and chord_fraction > WING_TIP_MINIMUM_CHORD:
        glyph = 'S'  # pale feather tips
    return glyph


def _spread_wing_row(
    *, edges: WingEdges, span_fraction: float, center: Point
) -> Iterator[tuple[int, int, str]]:
    """Yield one chord-wise row of a spread wing's pixels (x, y, glyph).

    Yields:
        Each pixel and its glyph.

    """
    feathers = 4
    # sawtooth trailing edge: each feather ends in a point toward the wing tip
    edge = (
        0.62 + 0.38 * ((span_fraction * feathers) % 1.0)
        if span_fraction < SPREAD_WING_EDGE_END
        else 0.5
    )
    lead = _between(start=edges.leading_root, end=edges.leading_tip, fraction=span_fraction)
    trail = _between(start=edges.trailing_root, end=edges.trailing_tip, fraction=span_fraction)
    chord_steps = max(8, int(edges.chord * 3.5))
    for chord_index in range(chord_steps + 1):
        chord_fraction = chord_index / chord_steps
        if chord_fraction > edge:
            continue
        view = world_to_view(vector=_between(start=lead, end=trail, fraction=chord_fraction))
        # feathers hang in screen space so an edge-on wing keeps a width
        view_y = view[1] - chord_fraction * edges.chord * 0.62
        yield (
            round(center[0] + view[0] - 0.5),
            round(center[1] - view_y - 0.5),
            _spread_wing_glyph(chord_fraction=chord_fraction, edge=edge),
        )


def _spread_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """Draw a spread wing seen in 3D (front and back views)."""
    edges = _spread_wing_edges(yaw=yaw, pose=pose, side=side)
    span_steps = max(10, int(edges.span * 3.5))
    for span_index in range(span_steps + 1):
        for x, y, glyph in _spread_wing_row(
            edges=edges, span_fraction=span_index / span_steps, center=center
        ):
            canvas.paint(x=x, y=y, glyph=glyph)


class SideWing(BaseModel):
    """A wing seen from the side: where it roots, which way it points and how big it is."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Point
    axis: Point
    perpendicular: Point
    span: float
    chord: float
    near: bool


def _side_wing_shape(*, yaw: float, pose: Pose, side: int, center: Point) -> SideWing:
    """Return a side-view wing: it pivots at the shoulder in the screen plane, like a lever.

    Returns:
        The wing.

    """
    center_x, center_y = center
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < SIDE_WING_NEAR_SINE
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    bias = (back * (math.cos(angle) + 0.4), -math.sin(angle))
    length = math.hypot(bias[0], bias[1])
    axis = (bias[0] / length, bias[1] / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return SideWing(
        root=(
            center_x + back * 1.5 + (0.0 if near else back * 0.5),
            center_y - 2.4 - (0.0 if near else 1.5),
        ),
        axis=axis,
        perpendicular=perpendicular,
        span=pose.wing_span * 1.15 * (1.0 if near else 0.82),
        chord=pose.wing_chord * (1.0 if near else 0.85),
        near=near,
    )


def _side_wing_level(*, chord_fraction: float) -> int:
    """Return a side wing pixel's brightness level (3 palest) from its place along the chord."""
    if chord_fraction < SIDE_WING_ROOT_BAND:
        return 3
    if chord_fraction < SIDE_WING_LEADING_BAND:
        return 2
    if chord_fraction < SIDE_WING_MIDDLE_BAND:
        return 1
    return 0


def _side_wing_samples(*, wing: SideWing) -> Iterator[tuple[int, int, str]]:
    """Yield a side wing's pixels (x, y, glyph).

    Yields:
        Each pixel and its glyph.

    """
    steps_along = max(12, int(wing.span * 4))
    steps_across = max(8, int(wing.chord * 4))
    feathers = 4
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.6 + 0.4 * ((span_fraction * feathers) % 1.0)
            if span_fraction < SIDE_WING_EDGE_END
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
            level = _side_wing_level(chord_fraction=chord_fraction)
            if not wing.near:
                level = max(0, level - 1)
            glyph = WING[level]
            if chord_fraction > edge - 0.12 and chord_fraction > WING_TIP_MINIMUM_CHORD:
                glyph = 'S' if wing.near else '2'
            yield round(x - 0.5), round(y - 0.5), glyph


def _side_wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Used for the east-ish and west-ish views, where a true 3D wing would collapse into a thin
    line. Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on
    the far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    wing = _side_wing_shape(yaw=yaw, pose=pose, side=side, center=center)
    for x, y, glyph in _side_wing_samples(wing=wing):
        canvas.paint(x=x, y=y, glyph=glyph)


def _wing(canvas: Canvas, *, yaw: float, pose: Pose, side: int, center: Point) -> None:
    """Draw one spread wing the way its view needs: as a lever from the side, else in 3D."""
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW_SINE:
        _side_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)
    else:
        _spread_wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings_behind(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Spread wings that sit behind the body (draw before draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth <= WING_FRONT_DEPTH:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


def draw_wings_front(canvas: Canvas, *, yaw: float, pose: Pose, center: Point) -> None:
    """Spread wings that sit in front of the body (draw after draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth > WING_FRONT_DEPTH:
            _wing(canvas, yaw=yaw, pose=pose, side=side, center=center)


class Horn(BaseModel):
    """One horn tuft: where it stands, how it leans, its pole colors and its height."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base_x: float
    base_y: float
    lean: float
    pole: str
    pole_dark: str
    height: float


def _draw_horn(canvas: Canvas, *, horn: Horn) -> None:
    """Draw one horn tuft, tapering to a tip colored with its magnet pole."""
    top = max(1, round(horn.base_y - horn.height))
    rows = max(2, round(horn.base_y - top))
    for step in range(rows + 1):
        progress = step / rows
        horn_y = round(horn.base_y - 0.5) - step
        if horn_y < 1:
            continue
        horn_x = horn.base_x + horn.lean * progress - 0.5
        half_width = (1.0 - progress) * 1.3 + 0.4
        left, right = round(horn_x - half_width), round(horn_x + half_width)
        for x in range(left, right + 1):
            glyph = '4' if x <= horn_x else '3'
            if progress > HORN_POLE_START:
                glyph = horn.pole if x <= horn_x else horn.pole_dark
            if step == rows:
                glyph = horn.pole
            canvas.paint(x=x, y=horn_y, glyph=glyph)


def _horns(canvas: Canvas, *, yaw: float, pose: Pose, center: Point, behind: bool) -> None:
    """Two tall horn tufts tipped with the magnet poles: red on one side, blue on the other.

    The poles belong to the owl's sides, so a turned owl shows them on the matching sides.
    """
    center_x, center_y = center
    for side in (-1, 1):
        direction = direction_vector(azimuth_degrees=yaw + side * 40.0, elevation_degrees=64.0)
        base_x, base_y, depth = project(
            point=direction,
            center=(center_x, center_y),
            radius_x=HEAD_RADII[0],
            radius_y=HEAD_RADII[1],
        )
        if (depth < 0.0) != behind:
            continue
        outward = 1 if base_x >= center_x else -1
        # a horn leans outward from the front and leans along the head's turn from the side
        lean = (
            outward * (1.2 + 0.8 * abs(math.cos(math.radians(yaw))))
            - math.sin(math.radians(yaw)) * 0.8
        )
        pole, pole_dark = ('D', 'E') if side == RED_SIDE else ('F', 'j')
        _draw_horn(
            canvas,
            horn=Horn(
                base_x=base_x,
                base_y=base_y,
                lean=lean,
                pole=pole,
                pole_dark=pole_dark,
                height=HORN_HEIGHT + pose.tuft_lift,
            ),
        )


class Head(BaseModel):
    """Where the head is drawn and which way it faces (its yaw already includes the turn)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    yaw: float
    eye_elevation: float


class SurfacePoint(BaseModel):
    """A head pixel's direction on the sphere: azimuth, elevation and angle off the facing."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    azimuth: float
    elevation: float
    relative: float


def _surface_point(*, normal: Vector, yaw: float) -> SurfacePoint:
    """Return where on the sphere a view-space normal points, relative to a facing direction.

    Returns:
        The point.

    """
    world = view_to_world(vector=normal)
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    return SurfacePoint(
        azimuth=azimuth,
        elevation=math.degrees(math.asin(max(-1.0, min(1.0, world[1])))),
        relative=angle_difference(angle=azimuth, reference=yaw),
    )


def _face_glyph(*, cell: Cell, normal: Vector, head: Head, point: SurfacePoint) -> str:
    """Return a head pixel's glyph before the eyes: feathers, nape collar, facial disc, bib.

    Returns:
        The glyph.

    """
    x, y = cell
    elevation = point.elevation
    relative = point.relative
    origin_x, origin_y = round(head.center_x), round(head.center_y)
    filings = 1 if filing_cell(x=x, y=y, origin=(origin_x, origin_y), period=4) else 0
    glyph = shade(ramp=FEATHER, normal_view=normal, shift=filings)
    if abs(relative) > NAPE_ANGLE and NAPE_BOTTOM_ELEVATION < elevation < NAPE_TOP_ELEVATION:
        glyph = shade(ramp=FACE_DISC, normal_view=normal)  # a tan collar at the nape
    # the facial disc: a rounded rectangle of tawny feathers with a dark rim
    disc = (abs(relative) / 72.0) ** 2.4 + (abs(elevation - 3.0) / 54.0) ** 2.4
    if disc <= 1.0 and abs(relative) < FACE_DISC_LIMIT:
        glyph = shade(ramp=FACE_DISC, normal_view=normal, shift=1)
        if disc > FACE_DISC_RIM:
            glyph = '7'
    # the cream throat bib under the beak
    if abs(relative) < BIB_ANGLE and elevation < BIB_ELEVATION:
        glyph = shade(ramp=BELLY, normal_view=normal, shift=1)
    return glyph


def _eye_glyph(*, glyph: str, head: Head, point: SurfacePoint, side: int) -> tuple[str, bool]:
    """Return a head pixel's glyph after one eye's socket, and whether it is in that socket.

    Returns:
        The glyph and whether the pixel is inside the socket.

    """
    offset_azimuth = angle_difference(
        angle=point.azimuth, reference=head.yaw + side * EYE_AZIMUTH
    ) * math.cos(math.radians(point.elevation))
    offset_elevation = point.elevation - head.eye_elevation
    distance = (
        abs(offset_azimuth / EYE_HALF_WIDTH) ** 3 + abs(offset_elevation / EYE_HALF_HEIGHT) ** 3
    )
    if distance <= 1.0 and abs(point.relative) < EYE_SOCKET_ANGLE:
        return ('P' if offset_elevation > EYE_DEEP_IRIS_OFFSET else 'O'), True
    if distance <= EYE_RING_DISTANCE and abs(point.relative) < EYE_SOCKET_ANGLE:
        return '6', False
    return glyph, False


def _rim_glyph(*, glyph: str, normal: Vector) -> str:
    """Return a head pixel's glyph with the cool rim light and the specular fringe applied.

    Returns:
        The glyph.

    """
    rim = normal[2] < RIM_DEPTH
    if (
        glyph in FEATHER
        and normal[2] < RIM_SHADOW_DEPTH
        and normal[0] > RIM_SHADOW_ACROSS
        and normal[1] < RIM_SHADOW_UPWARD
    ):
        return 'h'
    if (
        glyph in FEATHER
        and rim
        and dot(normal, LIGHT) > RIM_LIGHT_DOT
        and normal[1] > RIM_LIGHT_UPWARD
    ):
        return 'g'
    return glyph


def _paint_head_surface(canvas: Canvas, *, head: Head) -> list[set[Cell]]:
    """Paint the head's shaded surface and return each eye's socket pixels (left, right).

    Returns:
        The two sockets.
    """
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center=(head.center_x, head.center_y), radius_x=HEAD_RADII[0], radius_y=HEAD_RADII[1]
    ):
        point = _surface_point(normal=normal, yaw=head.yaw)
        glyph = _face_glyph(cell=(x, y), normal=normal, head=head, point=point)
        for index, side in enumerate((-1, 1)):
            glyph, inside = _eye_glyph(glyph=glyph, head=head, point=point, side=side)
            if inside:
                sockets[index].add((x, y))
        canvas.paint(x=x, y=y, glyph=_rim_glyph(glyph=glyph, normal=normal))
    return sockets


def _eye_direction(*, head: Head, pose: Pose, side: int) -> Vector:
    """Return the direction one eye looks in (side -1 is the left eye, 1 the right).

    Returns:
        The world direction.

    """
    return direction_vector(
        azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
        elevation_degrees=head.eye_elevation + pose.eye_look_elevation,
    )


def _lower_lid(canvas: Canvas, *, socket: set[Cell], lid: float) -> set[Cell]:
    """Paint the lid over the top of a socket and return the pixels still open.

    Returns:
        The open pixels.

    """
    top = min(y for _, y in socket)
    bottom = max(y for _, y in socket)
    lid_limit = top + (bottom - top + 1) * lid if lid > 0.0 else -99
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='6')
    return {cell for cell in socket if cell[1] >= lid_limit}


def _stamp_eye(
    canvas: Canvas, *, rows: list[str], center_screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp an eye shape, squeezed narrower as the eye turns away (the screen point's depth)."""
    depth = center_screen[2]
    squash = max(1, min(3, round(3 * depth * 1.1)))
    columns = {3: [0, 1, 2], 2: [0, 2], 1: [1]}[squash]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    squashed = [row.translate(str.maketrans(EYE_ROLES)) for row in squashed]
    left = round(center_screen[0] - squash / 2.0)
    top_row = round(center_screen[1] - 2.5)
    canvas.bitmap(rows=squashed, x=left, y=top_row, clip=open_cells)


def _draw_brow(canvas: Canvas, *, pose: Pose, socket: set[Cell], inner: int) -> None:
    """Draw the brow: a dark bar above the eye; inner end low when angry, high when sad.

    ``inner`` is the screen direction toward the beak.
    """
    columns = [x for x, _ in socket]
    top = min(y for _, y in socket)
    center_x_eye = (min(columns) + max(columns)) / 2.0
    for x in range(min(columns) - 1, max(columns) + 2):
        drop = 0
        toward_inner = (x - center_x_eye) * inner
        if toward_inner > 0:
            drop = 1 if pose.brow > 0 else -1 if pose.brow < 0 else 0
        canvas.paint(x=x, y=top - 1 + drop, glyph='6')
        if pose.brow > 0 and toward_inner > BROW_RIDGE_DISTANCE:
            canvas.paint(x=x, y=top - 1 + drop - 1, glyph='7')


def _draw_eyes(
    canvas: Canvas,
    *,
    head: Head,
    pose: Pose,
    shapes: Mapping[str, list[str]],
    sockets: list[set[Cell]],
) -> None:
    """Draw both eyes: pupil, lids, expression shapes and the fierce brow."""
    for index, glyph_name in enumerate((pose.eye_left, pose.eye_right)):
        center_screen = project(
            point=_eye_direction(head=head, pose=pose, side=(-1, 1)[index]),
            center=(head.center_x, head.center_y),
            radius_x=HEAD_RADII[0],
            radius_y=HEAD_RADII[1],
        )
        socket = sockets[index]
        if not socket or center_screen[2] < EYE_MINIMUM_DEPTH:
            continue
        open_cells = _lower_lid(canvas, socket=socket, lid=pose.eye_lid)
        if glyph_name in shapes:
            _stamp_eye(
                canvas, rows=shapes[glyph_name], center_screen=center_screen, open_cells=open_cells
            )
        _draw_brow(canvas, pose=pose, socket=socket, inner=1 if index == 0 else -1)


def _draw_beak(canvas: Canvas, *, head: Head, pose: Pose) -> None:
    """Draw the beak: two pixels head on, a hooked wedge from the side, open by ``beak_open``."""
    beak_direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=-13.0 + pose.head_nod
    )
    base_x, base_y, depth = project(
        point=beak_direction,
        center=(head.center_x, head.center_y),
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    )
    if depth <= BEAK_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
    if depth > BEAK_FRONT_DEPTH:  # facing the viewer: a two-pixel beak
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        canvas.paint(x=cell_x - 1, y=cell_y + 1, glyph='t')
    else:  # three-quarter or profile: a little hooked wedge pointing outward
        outward = 1 if base_x >= head.center_x else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        if depth < BEAK_PROFILE_DEPTH:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='t')
    for gap in range(pose.beak_open):
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph='o')
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph='o')


def draw_head(
    canvas: Canvas,
    *,
    yaw: float,
    pose: Pose,
    center: Point,
    shapes: Mapping[str, list[str]],
) -> None:
    """Head: filing-textured feathers, tawny facial disc, brow, amber eyes, throat bib, beak, horns.

    ``shapes`` are the eye shapes the pose's eye names choose from.
    """
    # The head turns about 28 degrees toward the viewer so side views still show a cheek and an eye.
    head = Head(
        center_x=center[0],
        center_y=center[1],
        yaw=yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw)),
        eye_elevation=4.0 + pose.head_nod,
    )
    _horns(canvas, yaw=head.yaw, pose=pose, center=center, behind=True)
    sockets = _paint_head_surface(canvas, head=head)
    _draw_eyes(canvas, head=head, pose=pose, shapes=shapes, sockets=sockets)
    _draw_beak(canvas, head=head, pose=pose)
    _horns(canvas, yaw=head.yaw, pose=pose, center=center, behind=False)


FILING_ANCHORS = ((-11, 4), (-12, 9), (-9, -1), (11, 4), (12, 9), (9, -1))


def draw_filings(canvas: Canvas, *, pose: Pose, center: Point) -> None:
    """Loose iron filings around the head, drawn after the outline so they stay single pixels."""
    center_x, center_y = center
    for index, (anchor_x, anchor_y) in enumerate(FILING_ANCHORS):
        phase = pose.tail_phase + index / 6.0
        wobble_x = round(math.sin(2.0 * math.pi * phase))
        wobble_y = round(math.cos(2.0 * math.pi * phase))
        x = round(center_x) + anchor_x + wobble_x
        y = round(center_y) + anchor_y + wobble_y
        if canvas.get(x=x, y=y) in FILING_FREE_GLYPHS:
            canvas.paint(x=x, y=y, glyph='g' if index % 2 == 0 else 'y')


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    finalize: bool = True,
    eye_glyphs: Mapping[str, list[str]] | None = None,
) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` are the eye shapes the pose's eye
    names choose from (default: the base ``EYE_GLYPHS``).

    Returns:
        The canvas.
    """
    pose = pose or Pose()
    shapes = EYE_GLYPHS if eye_glyphs is None else eye_glyphs
    yaw = YAW[direction]
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_offset_x
    body_y = BODY_CENTER[1] + pose.body_offset_y
    head_x = HEAD_CENTER[0] + pose.body_offset_x + pose.head_offset_x
    head_y = HEAD_CENTER[1] + pose.body_offset_y + pose.head_offset_y
    canvas.head_anchor = (head_x, head_y)
    facing_away = math.cos(math.radians(yaw)) < FACING_AWAY_COSINE
    draw_wings_behind(canvas, yaw=yaw, pose=pose, center=(body_x, body_y))
    if not facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=(body_x, body_y))
    if pose.feet:
        draw_feet(canvas, yaw=yaw, pose=pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw=yaw, pose=pose, center=(body_x, body_y))
    if facing_away:
        draw_tail(canvas, yaw=yaw, pose=pose, center=(body_x, body_y))
    draw_head(canvas, yaw=yaw, pose=pose, center=(head_x, head_y), shapes=shapes)
    draw_wings_front(canvas, yaw=yaw, pose=pose, center=(body_x, body_y))
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, field glow, ground shadow and filings. Call once, after the props are drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(strength=pose.glow)
    draw_shadow(canvas, center_x=16.0 + pose.shadow_offset_x, scale=pose.shadow)
    head_x, head_y = canvas.head_anchor
    draw_filings(canvas, pose=pose, center=(head_x, head_y))


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.
    """
    return draw_owl(direction, pose).rows()
