"""Argent: palette and drawing API for the 32x32 glyph-grid owl.

Design: a small, wiry owl, the lightest of the family. Deep navy feathers striped with sine
waves, a zigzag crest of spikes, spiky cheek feathers, a long wave-shaped tail, and two eyes that
are tiny oscilloscope screens in which phosphor-green waveforms show the mood (calm sine, jittery
spikes and squares, a flat line when sad or asleep). Teal-green wings with sawtooth feather tips
and a Lucid-cyan sine wave on the chest.

Everything is a function of a yaw angle. The body and head are shaded ellipsoids lit from the
upper left, and every part (screens, belly, wings, beak, crest) is placed on the sphere by angle,
so the eight directions come from one code path and cannot drift apart. The structure follows
Nixie's owl.py (same sheet format and pose model); the drawing is Argent's own.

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

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'
OUTLINE: Final = 'o'

# glyph: (red, green, blue, alpha). Navy body, phosphor-green screens and accents.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (8, 12, 34, 255),  # outline
    # chrome environment bands: sky (3 4 5 6), dark horizon (1 2), ground (7 8 9 a)
    '1': (10, 18, 46, 255),
    '2': (24, 44, 96, 255),
    '3': (52, 92, 160, 255),
    '4': (110, 156, 210, 255),
    '5': (176, 208, 236, 255),
    '6': (240, 248, 255, 255),
    '7': (58, 64, 90, 255),
    '8': (112, 122, 146, 255),
    '9': (176, 186, 206, 255),
    'a': (214, 208, 200, 255),
    # eye glass and its chrome rim
    'b': (3, 6, 16, 255),
    'e': (66, 78, 112, 255),
    'f': (196, 208, 230, 255),
    # blue-steel wing ramp
    'k': (10, 20, 58, 255),
    'K': (28, 56, 126, 255),
    'n': (58, 104, 190, 255),
    'N': (132, 190, 244, 255),
    # specular and rim lights
    'g': (170, 208, 255, 255),
    'G': (255, 255, 255, 255),
    'h': (72, 168, 240, 255),
    # nickel (idea bulb base)
    'y': (176, 182, 202, 255),
    'Y': (100, 106, 132, 255),
    'Z': (232, 236, 248, 255),
    # eye iris (Lucid cyan family): trace, hot, white-hot
    'O': (79, 227, 255, 255),
    'P': (170, 244, 255, 255),
    'Q': (255, 255, 255, 255),
    # cool-white halo
    'H': (190, 220, 255, 56),
    'I': (190, 220, 255, 24),
    # Lucid cyan
    'c': (79, 227, 255, 255),
    'C': (214, 252, 255, 255),
    'd': (24, 110, 140, 255),
    # beak and talons (warm brass, the one warm note)
    'B': (240, 196, 98, 255),
    't': (156, 102, 40, 255),
    # ground shadow / mercury puddle
    'z': (0, 0, 0, 96),
    'x': (0, 0, 0, 48),
    'R': (150, 190, 240, 150),  # puddle gleam
})

# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS: Final = frozenset('HIzxR')

EYE_HALF_WIDTH: Final = 25.0  # degrees of azimuth
EYE_HALF_HEIGHT: Final = 30.0  # degrees of elevation
WING: Final = 'kKnN'
# In a bitmap stamped onto the canvas, this glyph leaves the canvas as it is
CLEAR: Final = '.'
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
                if glyph != CLEAR and (clip is None or (x + column, y + row_index) in clip):
                    self.paint(x=x + column, y=y + row_index, glyph=glyph)

    def outline(self, glyph: str = OUTLINE) -> None:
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

    def halo(self, strength: float, *, near: str = 'H', far: str = 'I') -> None:
        """Soft glow rings around the outline. strength 0..1: 0 none, 0.5 near ring, 1 both."""
        if strength <= HALO_THRESHOLD:
            return
        outline_cells = [(x, y) for x, y in self.grid.cells() if self.grid.get(x=x, y=y) == OUTLINE]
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


def world_to_view(*, x: float, y: float, z: float) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space.

    Returns:
        The vector in view space.

    """
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def view_to_world(*, x: float, y: float, z: float) -> Vector:
    """Undo the camera pitch: a view-space vector back in world space.

    Returns:
        The vector in world space.

    """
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
    return sum(
        first_component * second_component
        for first_component, second_component in zip(first, second, strict=True)
    )


def shade(ramp: str, normal_view: Vector, *, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * len(ramp)) + shift))
    return ramp[index]


def ellipsoid_pixels(
    *, center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front.

    Yields:
        Each pixel and its normal.

    """
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))


def project(
    point: Vector, *, center_x: float, center_y: float, radius_x: float, radius_y: float
) -> Vector:
    """World point (unit-sphere space) to screen (x, y) plus view depth.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    view_x, view_y, view_z = world_to_view(x=point[0], y=point[1], z=point[2])
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(first: float, second: float) -> float:
    """Return ``first - second`` in degrees, wrapped to -180..180.

    Returns:
        The difference.

    """
    return (first - second + 180.0) % 360.0 - 180.0


# --------------------------------------------------------------------------------------
# Eye shapes drawn on the screens (3 wide, 5 tall, centered): 'O' trace, 'P' hot, 'Q' white-hot.
# --------------------------------------------------------------------------------------
EYE_GLYPHS: Final[Mapping[str, list[str]]] = {
    # the idle numeral: a zero with a hot heart
    '0': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'open': ['OPO', 'O.O', 'OQO', 'O.O', 'OPO'],
    'dot': ['...', '...', '.Q.', '...', '...'],
    'bar': ['...', '...', 'OPO', '...', '...'],
    'line': ['...', '...', '...', 'OOO', '...'],
    '1': ['.PO', '.O.', '.O.', '.O.', '.PO'],
    '8': ['OPO', 'O.O', 'OPO', 'O.O', 'OPO'],
    '7': ['OPO', '..O', '.O.', '.O.', '.O.'],
    '3': ['OPO', '..O', 'OPO', '..O', 'OPO'],
    'plus': ['...', '.O.', 'OQO', '.O.', '...'],
    'x': ['O.O', '.P.', '.Q.', '.P.', 'O.O'],
    'caret': ['...', '.P.', 'O.O', '...', '...'],
    'arc_up': ['...', '.O.', 'P.P', '...', '...'],
    'arc_down': ['...', '...', 'P.P', '.O.', '...'],
    'heart': ['...', 'O.O', 'PQP', '.O.', '...'],
    'bang': ['.O.', '.O.', '.P.', '...', '.Q.'],
    'question': ['OPO', '..O', '.O.', '...', '.Q.'],
    'spiral': ['OOO', 'O.O', 'OQ.', 'O..', 'OOO'],
    'star': ['.P.', 'OQO', '.P.', '...', '...'],
    'z': ['OOO', '.O.', 'O..', '...', '...'],
    'iris': ['.O.', 'OPO', 'OQO', 'OPO', '.O.'],
    'iris_half': ['...', '.O.', 'OPO', 'OQO', '.O.'],
}
# An eye shape's size on the screen, and the columns kept when the screen is narrower
EYE_SHAPE_WIDTH: Final = 3
EYE_SHAPE_HALF_HEIGHT: Final = 2.5
EYE_SHAPE_COLUMNS: Final[Mapping[int, list[int]]] = {3: [0, 1, 2], 2: [0, 2], 1: [1]}

# Mood names the shared pose modules use for the eyes, mapped to iris shapes.
EYE_ALIAS: Final = {
    'sine': 'iris',
    'sine_fast': 'iris',
    'sine_slow': 'iris_half',
    'sine_low': 'sad_small',
    'flat': 'line',
    'square': 'plus',
    'square_fast': 'plus',
    'spike': 'star',
    'spike_fast': 'star',
    'blip': 'dot',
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
    head_nod: float = 0.0  # degrees of pitch added to screen/beak elevation
    eye_left: str = 'sine'  # an EYE_ALIAS or EYE_GLYPHS name, or '' for dark glass
    eye_right: str = 'sine'
    eye_phase: float = 0.0  # kept for the shared pose modules; unused by the chrome eyes
    eye_lid: float = 0.0  # 0 open .. 1 closed (lid comes down from the top)
    eye_look_azimuth: float = 0.0  # degrees the screens glance
    eye_look_elevation: float = 0.0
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
    glow: float = 0.6  # outer halo strength 0..1
    gem: float = 0.7  # chest wave brightness 0..1
    tuft_lift: float = 0.0  # crest: pixels added to the spike height (negative lowers)
    tail_phase: float = 0.0  # the tail wave scrolls with this (0..1 is one full cycle)
    tail_lift: float = 0.0  # tail pixels raised at the tip
    beads: int = 2  # floating mercury beads orbiting the owl
    bead_phase: float = 0.0  # 0..1 is one full orbit
    ripple: float = -1.0  # puddle ripple ring radius 0..1 (negative: none)


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
BODY_CENTER: Final = (16.0, 20.2)
BODY_RADII: Final = (5.8, 6.0)
HEAD_CENTER: Final = (16.0, 11.4)
HEAD_RADII: Final = (8.8, 7.0)

# Chrome bands, by reflected elevation (top of the environment first): (threshold, glyph).
CHROME_BANDS: Final = (
    (0.7, '6'),
    (0.45, '5'),
    (0.2, '4'),
    (0.02, '3'),
    (-0.12, '1'),
    (-0.3, '7'),
    (-0.55, '8'),
    (-0.8, '9'),
)
# A surface this aligned with the light gets the hard highlight
CHROME_HIGHLIGHT: Final = 0.93
DARKER: Final = {
    '6': '5',
    '5': '4',
    '4': '3',
    '3': '2',
    '2': '1',
    '1': '1',
    'a': '9',
    '9': '8',
    '8': '7',
    '7': '7',
}


def chrome(normal: Vector, *, offset: float = 0.0) -> str:
    """Mirror-chrome shading: reflect the view ray off the surface and look up an environment.

    The environment is a stylized one (white sky, blue gradient, a dark horizon band, a pale
    ground), plus one hard highlight toward the upper-left light. The reflection ripples a
    little, like liquid metal.

    Returns:
        The glyph.

    """
    normal_x, normal_y, normal_z = normal
    if dot(normal, LIGHT) > CHROME_HIGHLIGHT:
        return '6'
    reflected_x = 2.0 * normal_z * normal_x
    reflected_y = 2.0 * normal_z * normal_y + offset + 0.1 * math.sin(reflected_x * 5.0)
    for threshold, glyph in CHROME_BANDS:
        if reflected_y > threshold:
            return glyph
    return 'a'


# A puddle smaller than this is not drawn; the puddle's dark core is where the normal faces the
# viewer at least this much
SHADOW_THRESHOLD: Final = 0.05
SHADOW_CORE_DEPTH: Final = 0.55


def scallop_cell(*, x: int, y: int, origin_x: int, origin_y: int) -> bool:
    """Chevron rows of the back feathers (a V pointing down), anchored to the body.

    Returns:
        Whether the pixel is on a chevron row.

    """
    return ((y - origin_y) + abs(x - origin_x) // 2) % 4 == 0


def draw_shadow(canvas: Canvas, pose: Pose, *, center_x: float) -> None:
    """A mercury puddle on the ground in the last rows, with an optional ripple ring."""
    scale = pose.shadow
    if scale <= SHADOW_THRESHOLD:
        return
    for x, y, normal in ellipsoid_pixels(
        center_x=center_x, center_y=30.8, radius_x=7.0 * scale, radius_y=1.9 * scale
    ):
        canvas.paint(x=x, y=y, glyph='z' if normal[2] > SHADOW_CORE_DEPTH else 'x', only_empty=True)
    if pose.ripple >= 0.0:
        radius = 2.0 + pose.ripple * 5.0 * scale
        for step in range(24):
            angle = step / 24.0 * 2.0 * math.pi
            x = round(center_x + math.cos(angle) * radius - 0.5)
            y = round(30.8 + math.sin(angle) * radius * 0.27 - 0.5)
            if canvas.get(x=x, y=y) in {'z', 'x', '@'}:
                canvas.paint(x=x, y=y, glyph='R')
    else:  # a small gleam of the sky on the puddle
        gleam_x = round(center_x - 2.5 * scale)
        if canvas.get(x=gleam_x, y=30) in {'z', 'x'}:
            canvas.paint(x=gleam_x, y=30, glyph='R')


# A bird facing this little sideways shows both feet (and a second toe)
FRONT_VIEW_LIMIT: Final = 0.4


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int = 27) -> None:
    """Two gunmetal talons. Toes point where the owl faces. Draw before the body."""
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    lateral = (math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw)))
    for side, lift, step in (
        (-1, pose.left_foot_lift, pose.left_foot_step),
        (1, pose.right_foot_lift, pose.right_foot_step),
    ):
        foot_x = center_x + lateral[0] * 2.4 * side + facing[0] * step
        foot_y = bottom + 1.0 - lift + lateral[2] * 0.9 * side + facing[2] * step * 0.5
        base_x, base_y = round(foot_x), round(foot_y)
        toe_x = round(foot_x + facing[0] * 2.0)
        toe_y = round(foot_y + facing[2] * 0.8)
        canvas.paint(x=base_x, y=base_y, glyph='B')
        canvas.paint(x=base_x, y=base_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 1, glyph='B')
        canvas.paint(x=toe_x, y=toe_y + 2, glyph='t')
        if abs(facing[0]) < FRONT_VIEW_LIMIT:  # front or back view: a second toe
            canvas.paint(x=base_x + 1, y=base_y + 1, glyph='B')
            canvas.paint(x=base_x - 1, y=base_y + 1, glyph='B')


class TailFrame(BaseModel):
    """Where a tail starts and which way it travels and ripples, for one facing."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    base_x: float
    base_y: float
    travel_x: float
    travel_y: float
    ripple_x: float
    ripple_y: float
    front_view: float
    side_view: float


# The three tail feathers: (strand, length factor); the middle one is longest
TAIL_STRANDS: Final = ((-1, 6.5), (0, 8.5), (1, 6.5))
TAIL_CELL_RADIUS_BIAS: Final = 0.3
# Tail blobs facing up more than this are shaded a ramp step lighter
TAIL_LIT_LIMIT: Final = 0.3


def tail_frame(yaw: float, *, center_x: float, center_y: float) -> TailFrame:
    """Return where the tail starts and travels for a facing.

    Returns:
        The frame.

    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    side_view = abs(facing[0])
    front_view = 1.0 - side_view
    return TailFrame(
        base_x=center_x - facing[0] * 2.6,
        base_y=center_y + 3.4,
        travel_x=-facing[0] * 0.75,
        travel_y=0.85 + 0.15 * front_view,
        ripple_x=front_view,
        ripple_y=side_view,
        front_view=front_view,
        side_view=side_view,
    )


def _paint_tail_disc(canvas: Canvas, *, cell: Cell, half_width: float) -> None:
    """Paint one soft round blob of a tail feather, shaded like the wing."""
    cell_x, cell_y = cell
    for step_x in range(-1, 2):
        for step_y in range(-1, 2):
            if step_x * step_x + step_y * step_y <= half_width * half_width + TAIL_CELL_RADIUS_BIAS:
                across = step_x / (half_width + 0.5)
                upward = -step_y / (half_width + 0.5)
                canvas.paint(
                    x=cell_x + step_x,
                    y=cell_y + step_y,
                    glyph=shade(
                        WING,
                        (
                            across,
                            upward,
                            math.sqrt(max(0.0, 1.0 - across * across - upward * upward)),
                        ),
                        shift=1 if upward > TAIL_LIT_LIMIT else 0,
                    ),
                )


def _draw_tail_strand(
    canvas: Canvas, frame: TailFrame, pose: Pose, *, strand: int, length: float
) -> None:
    """Draw one tail feather: a rippling chain of blobs, the middle one ending in a bead."""
    spread = strand * (1.0 + 1.4 * frame.front_view)
    steps = int(length * 2)
    for step in range(steps + 1):
        along = step / steps
        wave = 1.2 * math.sin(2.0 * math.pi * (0.8 * along + pose.tail_phase)) * (0.3 + 0.7 * along)
        x = (
            frame.base_x
            + frame.travel_x * length * along
            + frame.ripple_x * (wave + spread * along)
        )
        y = (
            frame.base_y
            + frame.travel_y * length * along
            + frame.ripple_y * (wave + strand * 1.1 * along)
            - pose.tail_lift * along
        )
        _paint_tail_disc(
            canvas,
            cell=(round(x - 0.5), round(y - 0.5)),
            half_width=1.3 * (1.0 - 0.6 * along) + 0.3,
        )
    if strand == 0:
        tip_x = (
            frame.base_x
            + frame.travel_x * length
            + frame.ripple_x * (1.2 * math.sin(2.0 * math.pi * (0.8 + pose.tail_phase)) + spread)
        )
        tip_y = (
            frame.base_y + frame.travel_y * length + frame.ripple_y * strand * 1.1 - pose.tail_lift
        )
        canvas.paint(x=round(tip_x - 0.5), y=round(tip_y - 0.5), glyph='N')


def draw_tail(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Three rounded chrome tail feathers that fan out and ripple.

    The middle one is longest and ends in a bead of mercury.
    """
    frame = tail_frame(yaw, center_x=center_x, center_y=center_y)
    reach = 0.7 + 0.3 * frame.side_view
    for strand, length_factor in TAIL_STRANDS:
        _draw_tail_strand(canvas, frame, pose, strand=strand, length=length_factor * reach)


class BodyShading(BaseModel):
    """What the body's pixels are shaded from: its middle, the way it faces and its wings."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    origin_x: int
    origin_y: int
    back: Vector
    breast: Vector
    wing_centers: tuple[float, ...]


# Back chevrons show where the surface faces away this much; breast flecks where it faces the
# viewer this much
BACK_CHEVRON_FACING: Final = 0.2
BREAST_FLECK_FACING: Final = 0.55
BREAST_FLECK_SPACING: Final = 5
# Folded wings sit this many degrees around from the facing, taper from -64 degrees up, reach
# 50 degrees to each side at most and stop at 56 degrees of elevation
FOLDED_WING_OFFSET: Final = 122.0
WING_FLOOR_ELEVATION: Final = -64.0
WING_TAPER_RANGE: Final = 118.0
WING_HALF_ARC: Final = 50.0
WING_CEILING_ELEVATION: Final = 56.0
# Feather lines every 10 degrees of elevation, up to 20 degrees; a bright bead below -34
FEATHER_LINE_SPACING: Final = 10.0
FEATHER_LINE_CEILING: Final = 20.0
WING_BEAD_CEILING: Final = -34.0


def _body_glyph(*, shading: BodyShading, x: int, y: int, normal: Vector) -> str:
    """Return the glyph for one body pixel: chrome, chevrons, flecks and the folded wings."""
    world = view_to_world(x=normal[0], y=normal[1], z=normal[2])
    glyph = chrome(normal, offset=-0.1)
    if dot(world, shading.back) > BACK_CHEVRON_FACING and scallop_cell(
        x=x, y=y, origin_x=shading.origin_x, origin_y=shading.origin_y
    ):
        glyph = DARKER[glyph]
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    if (
        dot(world, shading.breast) > BREAST_FLECK_FACING
        and (x - shading.origin_x + 2 * (y - shading.origin_y)) % BREAST_FLECK_SPACING == 0
    ):
        glyph = DARKER[glyph]  # breast feather flecks
    for wing_center in shading.wing_centers:
        taper = (elevation - WING_FLOOR_ELEVATION) / WING_TAPER_RANGE
        if (
            taper > 0.0
            and abs(angle_difference(azimuth, wing_center)) <= WING_HALF_ARC * math.sqrt(taper)
            and elevation < WING_CEILING_ELEVATION
        ):
            feather_line = (
                int((elevation - WING_FLOOR_ELEVATION) / FEATHER_LINE_SPACING) % 2 == 0
                and elevation < FEATHER_LINE_CEILING
            )
            glyph = shade(WING, normal, shift=-1 if feather_line else 0)
            if elevation < WING_BEAD_CEILING and (x + y) % 2 == 0:
                glyph = 'N'
    return glyph


def draw_body(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float) -> None:
    """The torso: a mirror-chrome drop, back chevrons, folded blue-steel wings, chest bead."""
    radius_x = BODY_RADII[0] + 0.5 * pose.breath
    radius_y = BODY_RADII[1] + 0.25 * pose.breath
    shading = BodyShading(
        origin_x=round(center_x),
        origin_y=round(center_y),
        back=direction_vector(azimuth_degrees=yaw + 180.0, elevation_degrees=0),
        breast=direction_vector(azimuth_degrees=yaw, elevation_degrees=-10),
        wing_centers=(
            (yaw + FOLDED_WING_OFFSET, yaw - FOLDED_WING_OFFSET) if pose.wings == 'folded' else ()
        ),
    )
    for x, y, normal in ellipsoid_pixels(
        center_x=center_x, center_y=center_y, radius_x=radius_x, radius_y=radius_y
    ):
        canvas.paint(x=x, y=y, glyph=_body_glyph(shading=shading, x=x, y=y, normal=normal))
    draw_chest_bead(canvas, yaw, pose, center_x=center_x, center_y=center_y)


# The chest bead shows from this depth; from the second it is the full ripple drop, below the
# first it is the small one; brightness thresholds pick its colors
CHEST_BEAD_MINIMUM_DEPTH: Final = 0.45
CHEST_BEAD_FULL_DEPTH: Final = 0.8
CHEST_BEAD_DIM: Final = 0.35
CHEST_BEAD_BRIGHT: Final = 0.7


def draw_chest_bead(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """A Lucid-cyan drop of light on the chest, shown when the chest faces the viewer."""
    direction = direction_vector(azimuth_degrees=yaw, elevation_degrees=-2)
    screen_x, screen_y, depth = project(
        direction,
        center_x=center_x,
        center_y=center_y + 0.5,
        radius_x=BODY_RADII[0],
        radius_y=BODY_RADII[1],
    )
    if depth < CHEST_BEAD_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(screen_x - 0.5), round(screen_y - 0.5)
    bright = pose.gem
    body = 'c' if bright > CHEST_BEAD_DIM else 'd'
    peak = 'C' if bright > CHEST_BEAD_BRIGHT else body
    if depth < CHEST_BEAD_FULL_DEPTH:
        canvas.paint(x=cell_x, y=cell_y - 1, glyph=peak)
        canvas.paint(x=cell_x, y=cell_y, glyph=body)
        canvas.paint(x=cell_x + 1, y=cell_y, glyph=body)
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='d')
    else:
        canvas.bitmap(rows=['.P.', 'cCc', 'ccc', '.d.'], x=cell_x - 1, y=cell_y - 2, clip=None)
        canvas.paint(x=cell_x, y=cell_y - 2, glyph=peak)
        for side in (-3, 3):
            canvas.paint(
                x=cell_x + side, y=cell_y + 1, glyph='d' if bright > CHEST_BEAD_DIM else '7'
            )


def _scaled_sum(base: Vector, direction: Vector, scale: float) -> Vector:
    """Return ``base + direction * scale``, component by component.

    Returns:
        The vector.

    """
    return (
        base[0] + direction[0] * scale,
        base[1] + direction[1] * scale,
        base[2] + direction[2] * scale,
    )


def _blend(first: Vector, first_scale: float, second: Vector, second_scale: float) -> Vector:
    """Return ``first * first_scale + second * second_scale``, component by component.

    Returns:
        The vector.

    """
    return (
        first[0] * first_scale + second[0] * second_scale,
        first[1] * first_scale + second[1] * second_scale,
        first[2] * first_scale + second[2] * second_scale,
    )


def _interpolate(start: Vector, end: Vector, fraction: float) -> Vector:
    """Return the point ``fraction`` of the way from ``start`` to ``end``.

    Returns:
        The point.

    """
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
        start[2] + (end[2] - start[2]) * fraction,
    )


class WingCorners(BaseModel):
    """The four corners of a spread wing, in world space."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector


# A feather's trailing edge: this fraction of the chord at its notch, the rest as a saw tooth
FEATHER_COUNT: Final = 4
SPREAD_EDGE_BASE: Final = 0.62
SPREAD_EDGE_TOOTH: Final = 0.38
SPREAD_EDGE_END: Final = 0.96
SPREAD_EDGE_AT_END: Final = 0.5
# Wing color bands by chord fraction (below the limit: the glyph), the bright feather tips
WING_BAND_LIMITS: Final = ((0.12, 'N'), (0.45, 'n'), (0.78, 'K'))
WING_BAND_LAST: Final = 'k'
FEATHER_TIP_WIDTH: Final = 0.12
FEATHER_TIP_FROM: Final = 0.5
# A spread wing's feathers hang this far down the screen per chord
WING_HANG: Final = 0.62


def _spread_wing_corners(yaw: float, pose: Pose, side: int) -> WingCorners:
    """Return the corners of a wing spread in 3D (the east-west views use ``_side_wing``)."""
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    shoulder = _blend(
        lateral, 4.0 + 3.4 * max(0.0, math.sin(angle)) * (1.0 - abs(math.sin(radians))), up, 1.6
    )
    tip_direction = _blend(lateral, math.cos(angle), up, math.sin(angle))
    tip = _scaled_sum(_scaled_sum(shoulder, tip_direction, pose.wing_span), facing, pose.wing_sweep)
    return WingCorners(
        leading_root=_scaled_sum(shoulder, facing, 1.2),
        trailing_root=_scaled_sum(shoulder, facing, -pose.wing_chord),
        leading_tip=_scaled_sum(tip, facing, 0.4),
        trailing_tip=_scaled_sum(tip, facing, -pose.wing_chord * 0.55),
    )


def _spread_wing_glyph(*, across: float, edge: float) -> str:
    """Return the glyph at a wing position (``across``: fraction of the chord)."""
    if across > edge - FEATHER_TIP_WIDTH and across > FEATHER_TIP_FROM:
        return 'N'  # bright feather tips
    for limit, glyph in WING_BAND_LIMITS:
        if across < limit:
            return glyph
    return WING_BAND_LAST


def _spread_wing(canvas: Canvas, yaw: float, pose: Pose, side: int, *, center: Point) -> None:
    center_x, center_y = center
    corners = _spread_wing_corners(yaw, pose, side)
    span_steps = max(20, int(pose.wing_span * 8))
    chord_steps = max(16, int(pose.wing_chord * 8))
    for span_index in range(span_steps + 1):
        along = span_index / span_steps
        # sawtooth trailing edge: each feather ends in a point toward the wing tip
        edge = (
            SPREAD_EDGE_BASE + SPREAD_EDGE_TOOTH * ((along * FEATHER_COUNT) % 1.0)
            if along < SPREAD_EDGE_END
            else SPREAD_EDGE_AT_END
        )
        lead = _interpolate(corners.leading_root, corners.leading_tip, along)
        trail = _interpolate(corners.trailing_root, corners.trailing_tip, along)
        for chord_index in range(chord_steps + 1):
            across = chord_index / chord_steps
            if across > edge:
                continue
            wing_point = _interpolate(lead, trail, across)
            view_x, view_y, _ = world_to_view(x=wing_point[0], y=wing_point[1], z=wing_point[2])
            # feathers hang in screen space so an edge-on wing keeps a width
            view_y -= across * pose.wing_chord * WING_HANG
            canvas.paint(
                x=round(center_x + view_x - 0.5),
                y=round(center_y - view_y - 0.5),
                glyph=_spread_wing_glyph(across=across, edge=edge),
            )


class SideWing(BaseModel):
    """A wing seen from the side: where it pivots and its axis and width directions on screen."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    near: bool
    span: float
    chord: float
    root: Point
    axis: Point
    perpendicular: Point


# A side view: the wing is "near" when the owl faces away from it or is nearly face on
NEAR_FACING_LIMIT: Final = 0.3
FAR_WING_LIFT_DEGREES: Final = 18.0
FAR_WING_SPAN_SCALE: Final = 0.82
FAR_WING_CHORD_SCALE: Final = 0.85
SIDE_WING_SPAN_SCALE: Final = 1.15
SIDE_WING_BACKSWEEP: Final = 0.4
SIDE_WING_SLANT: Final = 0.3
# Side wing color levels by chord fraction (below the limit: the level into ``WING``)
SIDE_WING_LEVEL_LIMITS: Final = ((0.14, 3), (0.45, 2), (0.78, 1))
SIDE_WING_EDGE_BASE: Final = 0.6
SIDE_WING_EDGE_TOOTH: Final = 0.4
SIDE_WING_EDGE_END: Final = 0.95
SIDE_WING_EDGE_AT_END: Final = 0.45
SIDE_WING_TAPER: Final = 0.4
SIDE_WING_CHORD_ORIGIN: Final = 0.25


def _side_wing_geometry(yaw: float, pose: Pose, side: int, *, center: Point) -> SideWing:
    """Return how a side-on wing lies on the screen."""
    center_x, center_y = center
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < NEAR_FACING_LIMIT
    angle = math.radians(pose.wing_angle + (0.0 if near else FAR_WING_LIFT_DEGREES))
    bias = (back * (math.cos(angle) + SIDE_WING_BACKSWEEP), -math.sin(angle))
    length = math.hypot(*bias)
    axis = (bias[0] / length, bias[1] / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * SIDE_WING_SLANT < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return SideWing(
        near=near,
        span=pose.wing_span * SIDE_WING_SPAN_SCALE * (1.0 if near else FAR_WING_SPAN_SCALE),
        chord=pose.wing_chord * (1.0 if near else FAR_WING_CHORD_SCALE),
        root=(
            center_x + back * 1.5 + (0.0 if near else back * 0.5),
            center_y - 2.4 - (0.0 if near else 1.5),
        ),
        axis=axis,
        perpendicular=perpendicular,
    )


def _side_wing_glyph(*, wing: SideWing, across: float, edge: float) -> str:
    """Return the glyph at a side wing position (``across``: fraction of the chord)."""
    level = 0
    for limit, limit_level in SIDE_WING_LEVEL_LIMITS:
        if across < limit:
            level = limit_level
            break
    if not wing.near:
        level = max(0, level - 1)
    if across > edge - FEATHER_TIP_WIDTH and across > FEATHER_TIP_FROM:
        return 'N' if wing.near else 'n'
    return WING[level]


def _side_wing(canvas: Canvas, yaw: float, pose: Pose, side: int, *, center: Point) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever.

    Used for the east-ish and west-ish views, where a true 3D wing would collapse into a thin
    line. Wing angle 90 points straight up, 0 straight back, negative down and back. The wing on
    the far side is drawn a little higher, shorter and darker, so the pair reads as two wings.
    """
    wing = _side_wing_geometry(yaw, pose, side, center=center)
    steps_along = max(24, int(wing.span * 9))
    steps_across = max(16, int(wing.chord * 9))
    for along_index in range(steps_along + 1):
        along = along_index / steps_along
        edge = (
            SIDE_WING_EDGE_BASE + SIDE_WING_EDGE_TOOTH * ((along * FEATHER_COUNT) % 1.0)
            if along < SIDE_WING_EDGE_END
            else SIDE_WING_EDGE_AT_END
        )
        width = wing.chord * (1.0 - SIDE_WING_TAPER * along)
        for across_index in range(steps_across + 1):
            across = across_index / steps_across
            if across > edge:
                continue
            x = (
                wing.root[0]
                + wing.axis[0] * wing.span * along
                + wing.perpendicular[0] * width * (across - SIDE_WING_CHORD_ORIGIN)
            )
            y = (
                wing.root[1]
                + wing.axis[1] * wing.span * along
                + wing.perpendicular[1] * width * (across - SIDE_WING_CHORD_ORIGIN)
            )
            canvas.paint(
                x=round(x - 0.5),
                y=round(y - 0.5),
                glyph=_side_wing_glyph(wing=wing, across=across, edge=edge),
            )


# Views this far from face on or away use the side wing; a wing this far toward the viewer is in
# front of the body
SIDE_VIEW_LIMIT: Final = 0.5
WING_FRONT_DEPTH: Final = 0.3


def _wing(canvas: Canvas, yaw: float, pose: Pose, side: int, *, center: Point) -> None:
    if abs(math.sin(math.radians(yaw))) > SIDE_VIEW_LIMIT:
        _side_wing(canvas, yaw, pose, side, center=center)
    else:
        _spread_wing(canvas, yaw, pose, side, center=center)


def draw_wings_behind(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Spread wings that sit behind the body (draw before draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth <= WING_FRONT_DEPTH:
            _wing(canvas, yaw, pose, side, center=(center_x, center_y))


def draw_wings_front(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, center_y: float
) -> None:
    """Spread wings that sit in front of the body (draw after draw_body)."""
    if pose.wings != 'spread':
        return
    radians = math.radians(yaw)
    for side in (-1, 1):
        depth = -math.sin(radians) * side
        if depth > WING_FRONT_DEPTH:
            _wing(canvas, yaw, pose, side, center=(center_x, center_y))


# Plume discs: lit a ramp step further where they face up (``PLUME_LIT_NORMAL``)
PLUME_LIT_NORMAL: Final = 0.1
PLUME_STEPS: Final = 26
PLUME_SWAY: Final = 0.1
PLUME_TIP_RADIUS: Final = 1.1
PLUME_MINIMUM_RADIUS: Final = 0.9
PLUME_MINIMUM_CENTER_Y: Final = 2.4


def _soft_disc(canvas: Canvas, center: Point, radius: float) -> None:
    """Paint a small shaded disc of the wing's ramp."""
    center_x, center_y = center
    for x, y, normal in ellipsoid_pixels(
        center_x=center_x, center_y=center_y, radius_x=radius, radius_y=radius
    ):
        canvas.paint(
            x=x, y=y, glyph=shade(WING, normal, shift=2 if normal[1] > PLUME_LIT_NORMAL else 1)
        )


def _plume_world(facing: Vector, pose: Pose, fraction: float) -> Vector:
    """Return one point of the crest's curve in head space (``fraction`` 0 root .. 1 tip)."""
    sway = PLUME_SWAY * math.sin(2.0 * math.pi * (pose.tail_phase + fraction * 0.7)) * fraction
    forward = 0.5 - 1.75 * fraction + sway
    height = (
        0.8
        + 0.2 * pose.tuft_lift / 2.0
        + 0.72 * math.sin(math.pi * min(1.0, fraction * 0.9))
        - 0.1 * fraction
    )
    return (facing[0] * forward, height, facing[2] * forward)


def _paint_plume_disc(
    canvas: Canvas, *, view: Vector, fraction: float, center: Point, is_tip: bool
) -> None:
    """Paint the crest's disc at a point of its curve, its radius tapering to the tip."""
    center_x, center_y = center
    radius = PLUME_MINIMUM_RADIUS + 2.5 * (1.0 - fraction) ** 0.7
    screen_x = center_x + view[0] * HEAD_RADII[0]
    # keep the outline inside the frame
    screen_y = max(PLUME_MINIMUM_CENTER_Y + radius, center_y - view[1] * HEAD_RADII[1])
    if is_tip:
        radius = PLUME_TIP_RADIUS
    _soft_disc(canvas, (screen_x, screen_y), max(radius, PLUME_MINIMUM_RADIUS))


def _plume(canvas: Canvas, yaw: float, pose: Pose, *, center: Point, behind: bool) -> None:
    """The crest: one long lock of liquid chrome that rises off the brow and ends in a bead.

    It sweeps back as a 3D curve in head space, so it reads from every direction (from behind
    it hangs down the nape). Samples behind the head are drawn first, those in front last.
    """
    facing = direction_vector(azimuth_degrees=yaw, elevation_degrees=0)
    for step in range(PLUME_STEPS + 1):
        fraction = step / PLUME_STEPS
        plume_point = _plume_world(facing, pose, fraction)
        view = world_to_view(x=plume_point[0], y=plume_point[1], z=plume_point[2])
        if (view[2] < 0.0) != behind:
            continue
        _paint_plume_disc(
            canvas, view=view, fraction=fraction, center=center, is_tip=step == PLUME_STEPS
        )


class HeadFrame(BaseModel):
    """Where the head is and where its eyes are, for one frame."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    center_x: float
    center_y: float
    eye_elevation: float


# The eyes sit this many degrees to each side of the facing, and 3 degrees above it
EYE_AZIMUTH: Final = 38.0
EYE_BASE_ELEVATION: Final = 3.0
# The head turns against the body by this much per unit of the body's sine
HEAD_COUNTER_TURN: Final = 28.0
# A socket is the pixels whose superellipse distance from the eye is within 1; its rim within this
EYE_SUPERELLIPSE_POWER: Final = 2.6
EYE_RIM_DISTANCE: Final = 1.55
RIM_LIT_NORMAL: Final = 0.2
HEAD_BACK_FACING: Final = 0.25
# An eye shows when its screen faces the viewer this much
EYE_MINIMUM_DEPTH: Final = 0.3
EYE_SHAPE_DEPTH_SCALE: Final = 1.1
# With no lid, ``lid_limit`` is this far above every pixel
NO_LID: Final = -99
# The beak: from this depth it shows; from the second it is seen head on; below the third its
# tip is shown too
BEAK_MINIMUM_DEPTH: Final = 0.15
BEAK_FRONT_DEPTH: Final = 0.7
BEAK_SIDE_TIP_DEPTH: Final = 0.45
BEAK_ELEVATION: Final = -17.0


def _socket_distance(*, head: HeadFrame, side: int, azimuth: float, elevation: float) -> float:
    """Return how far a head surface point is from one eye's center, 1.0 being the socket's edge."""
    offset_azimuth = angle_difference(azimuth, head.yaw + side * EYE_AZIMUTH) * math.cos(
        math.radians(elevation)
    )
    offset_elevation = elevation - head.eye_elevation
    return (
        abs(offset_azimuth / EYE_HALF_WIDTH) ** EYE_SUPERELLIPSE_POWER
        + abs(offset_elevation / EYE_HALF_HEIGHT) ** EYE_SUPERELLIPSE_POWER
    )


def _paint_head_surface(canvas: Canvas, head: HeadFrame) -> list[set[Cell]]:
    """Paint the chrome head with its eye sockets and rims.

    Returns:
        The left and right eye sockets' pixels.
    """
    back = direction_vector(azimuth_degrees=head.yaw + 180.0, elevation_degrees=0)
    origin_x, origin_y = round(head.center_x), round(head.center_y)
    sockets: list[set[Cell]] = [set(), set()]
    for x, y, normal in ellipsoid_pixels(
        center_x=head.center_x,
        center_y=head.center_y,
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    ):
        world = view_to_world(x=normal[0], y=normal[1], z=normal[2])
        elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
        glyph = chrome(normal, offset=0.3)
        if dot(world, back) > HEAD_BACK_FACING and scallop_cell(
            x=x, y=y, origin_x=origin_x, origin_y=origin_y
        ):
            glyph = DARKER[glyph]
        azimuth = math.degrees(math.atan2(world[0], world[2]))
        for index, side in enumerate((-1, 1)):
            distance = _socket_distance(head=head, side=side, azimuth=azimuth, elevation=elevation)
            if distance <= 1.0:
                glyph = 'b'
                sockets[index].add((x, y))
            elif distance <= EYE_RIM_DISTANCE:
                glyph = 'f' if dot(normal, LIGHT) > RIM_LIT_NORMAL else 'e'
        canvas.paint(x=x, y=y, glyph=glyph)
    return sockets


def _paint_lid(canvas: Canvas, *, socket: set[Cell], eye_lid: float) -> set[Cell]:
    """Paint the lid coming down over an eye socket.

    Returns:
        The socket's pixels the lid leaves open.
    """
    rows = [y for _, y in socket]
    top, bottom = min(rows), max(rows)
    lid_limit = top + (bottom - top + 1) * eye_lid if eye_lid > 0.0 else NO_LID
    for x, y in socket:
        if y < lid_limit:
            canvas.paint(x=x, y=y, glyph='e' if y >= lid_limit - 1 else '9')
    return {cell for cell in socket if cell[1] >= lid_limit}


def _paint_eye_shape(
    canvas: Canvas, *, rows: list[str], screen: Vector, open_cells: set[Cell]
) -> None:
    """Stamp an eye shape on a screen, squashed to the columns its depth leaves."""
    width = max(1, min(EYE_SHAPE_WIDTH, round(EYE_SHAPE_WIDTH * screen[2] * EYE_SHAPE_DEPTH_SCALE)))
    columns = EYE_SHAPE_COLUMNS[width]
    squashed = [''.join(row[column] for column in columns) for row in rows]
    canvas.bitmap(
        rows=squashed,
        x=round(screen[0] - width / 2.0),
        y=round(screen[1] - EYE_SHAPE_HALF_HEIGHT),
        clip=open_cells,
    )


def _paint_eyes(
    canvas: Canvas,
    *,
    head: HeadFrame,
    pose: Pose,
    sockets: list[set[Cell]],
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Paint both eyes' lids and the shapes on their screens."""
    for index, (side, shape_name) in enumerate(((-1, pose.eye_left), (1, pose.eye_right))):
        direction = direction_vector(
            azimuth_degrees=head.yaw + side * EYE_AZIMUTH + pose.eye_look_azimuth,
            elevation_degrees=head.eye_elevation + pose.eye_look_elevation,
        )
        screen = project(
            direction,
            center_x=head.center_x,
            center_y=head.center_y,
            radius_x=HEAD_RADII[0],
            radius_y=HEAD_RADII[1],
        )
        socket = sockets[index]
        if not socket or screen[2] < EYE_MINIMUM_DEPTH:
            continue
        open_cells = _paint_lid(canvas, socket=socket, eye_lid=pose.eye_lid)
        name = EYE_ALIAS.get(shape_name, shape_name)
        if name in eye_glyphs:
            _paint_eye_shape(canvas, rows=eye_glyphs[name], screen=screen, open_cells=open_cells)


def _paint_beak(canvas: Canvas, *, head: HeadFrame, pose: Pose) -> None:
    """Paint the gunmetal beak where the head faces (nothing when it faces away)."""
    direction = direction_vector(
        azimuth_degrees=head.yaw, elevation_degrees=BEAK_ELEVATION + pose.head_nod
    )
    base_x, base_y, depth = project(
        direction,
        center_x=head.center_x,
        center_y=head.center_y,
        radius_x=HEAD_RADII[0],
        radius_y=HEAD_RADII[1],
    )
    if depth <= BEAK_MINIMUM_DEPTH:
        return
    cell_x, cell_y = round(base_x - 0.5), round(base_y - 0.5)
    if depth > BEAK_FRONT_DEPTH:
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x - 1, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        canvas.paint(x=cell_x - 1, y=cell_y + 1, glyph='t')
    else:
        outward = 1 if base_x >= head.center_x else -1
        canvas.paint(x=cell_x, y=cell_y, glyph='B')
        canvas.paint(x=cell_x + outward, y=cell_y, glyph='B')
        canvas.paint(x=cell_x, y=cell_y + 1, glyph='t')
        if depth < BEAK_SIDE_TIP_DEPTH:
            canvas.paint(x=cell_x + outward * 2, y=cell_y + 1, glyph='t')
    for gap in range(pose.beak_open):
        canvas.paint(x=cell_x, y=cell_y + 2 + gap, glyph='o')
        canvas.paint(x=cell_x - 1, y=cell_y + 2 + gap, glyph='o')


def draw_head(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    *,
    center: Point,
    eye_glyphs: Mapping[str, list[str]],
) -> None:
    """Head: smooth chrome, a dark horizon mask, glossy eyes with cyan irises and a gunmetal beak.

    The flowing plume is drawn behind the head first and in front of it last.
    """
    head = HeadFrame(
        yaw=yaw + pose.head_turn - HEAD_COUNTER_TURN * math.sin(math.radians(yaw)),
        center_x=center[0],
        center_y=center[1],
        eye_elevation=EYE_BASE_ELEVATION + pose.head_nod,
    )
    _plume(canvas, head.yaw, pose, center=center, behind=True)
    sockets = _paint_head_surface(canvas, head)
    _paint_eyes(canvas, head=head, pose=pose, sockets=sockets, eye_glyphs=eye_glyphs)
    _paint_beak(canvas, head=head, pose=pose)
    _plume(canvas, head.yaw, pose, center=center, behind=False)


def draw_beads(canvas: Canvas, pose: Pose, *, center_x: float, center_y: float) -> None:
    """Loose beads of mercury orbiting the owl; the near ones are bigger."""
    for index in range(pose.beads):
        angle = 2.0 * math.pi * (pose.bead_phase + index / max(1, pose.beads))
        x = center_x + 10.0 * math.cos(angle)
        y = center_y - 1.0 + 4.0 * math.sin(angle) - 3.0 * index
        cell_x, cell_y = round(x - 0.5), round(y - 0.5)
        if math.sin(angle) > 0.0:
            canvas.bitmap(rows=['56', '43'], x=cell_x, y=cell_y)
        else:
            canvas.paint(x=cell_x, y=cell_y, glyph='5')


# The owl faces away (its tail is drawn over the body) when its yaw cosine is below this
FACING_AWAY_COSINE: Final = -0.2


def draw_owl(
    direction: str,
    pose: Pose | None = None,
    *,
    finalize: bool = True,
    eye_glyphs: Mapping[str, list[str]] = EYE_GLYPHS,
) -> Canvas:
    """Draw the whole owl facing `direction` ('s', 'se', ..., 'sw').

    With finalize=False the outline, halo and shadow are skipped so a module can add props first;
    then call finalize_canvas(canvas, pose). ``eye_glyphs`` holds the eye shapes the pose's eyes
    may name (a module with shapes of its own passes ``EYE_GLYPHS`` plus those).

    Returns:
        The canvas.

    """
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    body_x = BODY_CENTER[0] + pose.body_offset_x
    body_y = BODY_CENTER[1] + pose.body_offset_y
    head_x = HEAD_CENTER[0] + pose.body_offset_x + pose.head_offset_x
    head_y = HEAD_CENTER[1] + pose.body_offset_y + pose.head_offset_y
    facing_away = math.cos(math.radians(yaw)) < FACING_AWAY_COSINE
    draw_wings_behind(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if not facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=body_x, bottom=round(body_y + BODY_RADII[1]))
    draw_body(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_head(canvas, yaw, pose, center=(head_x, head_y), eye_glyphs=eye_glyphs)
    draw_wings_front(canvas, yaw, pose, center_x=body_x, center_y=body_y)
    draw_beads(canvas, pose, center_x=body_x, center_y=body_y)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline, halo and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    canvas.halo(pose.glow)
    draw_shadow(canvas, pose, center_x=16.0 + pose.shadow_offset_x)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Convenience: the finished frame as 32 strings.

    Returns:
        The rows.

    """
    return draw_owl(direction, pose).rows()
