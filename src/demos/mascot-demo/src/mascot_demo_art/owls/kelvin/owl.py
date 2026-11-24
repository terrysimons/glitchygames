"""Kelvin: palette and drawing API for the 32x32 glyph-grid snowy owl.

Design: a big, round, frost-white snowy owl with sparse ice-blue barring, three ice-crystal
shards on the crown (Lucid-cyan tips), pale-gold eyes, feathered feet, and breath that fogs.
A small cyan snowflake sits on the chest and on the back.

Everything is a function of a yaw angle. The head, body and folded wings are shaded ellipsoids lit
from the upper left, and every feature (eyes, beak, shards, snowflake, barring) is placed on the
sphere by azimuth, so the eight directions come from one code path and west views are real
renders (nothing is mirrored, nothing can read backwards). Structure follows the pose model of
the sibling owls (Hertz, Triode); the drawing is Kelvin's own.

Conventions: x grows right, y grows down, a frame is a list of 32 strings of 32 glyphs.
"""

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

# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY: Final = '@'

# Each glyph maps to its red, green, blue and alpha
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
    '@': (255, 0, 255, 255),  # transparency key
    'o': (28, 40, 88, 255),  # outline, deep frost navy
    # frost-white feather ramp, shadow to light
    '1': (84, 106, 156, 255),
    '2': (130, 156, 204, 255),
    '3': (176, 200, 232, 255),
    '4': (218, 234, 248, 255),
    '5': (248, 252, 255, 255),
    # ice-blue barring ramp, shadow to light
    'a': (46, 92, 156, 255),
    'b': (76, 130, 200, 255),
    'd': (114, 168, 228, 255),
    'e': (152, 204, 244, 255),
    'f': (192, 228, 250, 255),
    # Lucid cyan and crystal
    'c': (79, 227, 255, 255),
    'C': (206, 248, 255, 255),
    'h': (34, 132, 176, 255),
    # eyes
    'y': (244, 200, 64, 255),
    'Y': (198, 140, 34, 255),
    'p': (14, 18, 40, 255),
    'w': (255, 255, 255, 255),
    # beak and claws
    'k': (52, 60, 88, 255),
    'K': (112, 122, 150, 255),
    'j': (36, 40, 64, 255),
    # soft glyphs: breath fog and ground shadow
    # breath fog: translucent white (i l m n s) and pale ice blue (t A B D), alpha 235 down to 55
    'i': (255, 255, 255, 235),
    'l': (255, 255, 255, 185),
    'm': (252, 254, 255, 140),
    'n': (250, 253, 255, 95),
    's': (248, 252, 255, 55),
    't': (200, 230, 255, 190),
    'A': (196, 228, 255, 140),
    'B': (190, 224, 255, 95),
    'D': (186, 222, 255, 58),
    'z': (20, 30, 70, 90),
    'x': (20, 30, 70, 46),
    # emotes: heart, water, anger, bulb
    'L': (255, 122, 168, 255),
    'M': (255, 206, 222, 255),
    'N': (206, 62, 120, 255),
    'q': (96, 176, 255, 255),
    'Q': (186, 224, 255, 255),
    'r': (232, 72, 72, 255),
    'R': (150, 32, 48, 255),
    'u': (255, 226, 120, 255),
    'U': (255, 252, 214, 255),
    'v': (212, 168, 54, 255),
})
FOG_GLYPHS = 'ilmnstABD'
SOFT_GLYPHS = frozenset('zx' + FOG_GLYPHS)
FEATHER = '12345'
BAR = 'abdef'

BODY_CENTER_X: Final = 16.0
BODY_CENTER_Y: Final = 21.0
BODY_RX: Final = 9.5
BODY_RY: Final = 7.6
HEAD_CENTER_X: Final = 16.0
HEAD_CENTER_Y: Final = 12.5
HEAD_R: Final = 8.1
LIGHT: Final = (-0.42, -0.52, 0.74)
FRAMING_SHIFT: Final = 1.5
WING_TILT: Final = 0.45
TILT: Final = 0.4  # how far toward-the-viewer things drop on screen (three-quarter top-down view)

# The four pixels next to a pixel
CROSS_STEPS: Final[tuple[Cell, ...]] = ((1, 0), (-1, 0), (0, 1), (0, -1))

# Shading: the light dot product at or above each threshold raises the level by one (0..4), and a
# pixel on the lower or right rim of the shape is one level darker.
SHADE_THRESHOLDS: Final = (-0.15, 0.15, 0.45, 0.75)
RIM_DISTANCE: Final = 0.78
RIM_RIGHT: Final = 0.1
RIM_BOTTOM: Final = 0.35

# Where each feature starts to show: how far toward the viewer a point on a shape must face
BEAK_HIDDEN_DEPTH: Final = -0.05
BEAK_FRONT_DEPTH: Final = 0.5
EYE_HIDDEN_DEPTH: Final = 0.12
EYE_MINIMUM_SCALE: Final = 0.34
BROW_DEPTH: Final = 0.3
SNOWFLAKE_DEPTH: Final = 0.45
SNOWFLAKE_MARKS: Final = ((0.0, 12.0), (180.0, -14.0))

# Feather barring density (percent of bar columns) on the body and head
BODY_FRONT_FORWARD: Final = 0.35
BODY_FRONT_BAR_PERCENT: Final = 7
BODY_SIDE_BAR_PERCENT: Final = 40
HEAD_LOW_NORMAL_Y: Final = 0.62
HEAD_HIGH_NORMAL_Y: Final = -0.42
HEAD_BACK_BAR_PERCENT: Final = 38
HEAD_TOP_BAR_PERCENT: Final = 22

# Stamps stay this far inside the frame
STAMP_MARGIN: Final = 2

# Feet: two rows of three glyphs, claws painted in the row below
FOOT_ROWS: Final = ('3444', '2333')
FOOT_WIDTH: Final = 3
FOOT_TOP_LIMIT: Final = 28

# Ground shadow: (row, glyph, width scale)
SHADOW_ROWS: Final = ((30, 'z', 0.7), (31, 'x', 1.0))

# Tail: strand samples from root to tip
TAIL_TIP_START: Final = 0.9
TAIL_TIP_CORE_WIDTH: Final = 0.8
TAIL_WIDE_HALF: Final = 2.2
TAIL_CRYSTAL_HALF: Final = 2.4
TAIL_BAR_ROW: Final = 2

# Folded wing
WING_EDGE_DISTANCE: Final = 0.72
WING_TIP_ROW: Final = 0.55
WING_TIP_DEPTH: Final = 0.22
WING_BARRING_TOP: Final = -0.45
WING_BARRING_CUTOFF: Final = 3
WING_BEHIND_FORWARD: Final = 0.3
WING_BEHIND_COSINE: Final = -0.3
FOLDED_BEHIND_FORWARD: Final = -0.3
TAIL_FRONT_COSINE: Final = -0.3

# Spread wing
SPREAD_TIP_ACROSS: Final = 0.8
SPREAD_EDGE_ACROSS: Final = 0.5
SPREAD_LEADING_ACROSS: Final = 0.28
SPREAD_TRAILING_ACROSS: Final = 0.7
SPREAD_TIP_PERIOD: Final = 3

# Fog: the exhale shows for this many frames after it begins
FOG_LAST_AGE: Final = 6
FOG_SIDE_FACING: Final = 0.3
FOG_BACK_FACING: Final = -0.01
FOG_MINIMUM_DENSITY: Final = 0.12
FOG_SOLID_DENSITY: Final = 0.7
FOG_AMPLITUDES: Final = (1.0, 1.2, 1.25, 1.1, 0.9, 0.62, 0.34)
# (age-independent) puffs: (drift share, rise share, weight)
FOG_PUFFS: Final = ((1.0, 0.4, 1.0), (0.5, 1.2, 0.85), (1.4, 0.0, 0.75), (0.8, 0.7, 0.7))
# Density at or above which a fog pixel takes the glyph: (threshold, white glyph, tinted glyph)
FOG_GLYPHS_BY_DENSITY: Final = (
    (0.9, 'i', 'i'),
    (0.72, 'l', 'l'),
    (0.56, 'm', 'm'),
    (0.42, 'n', 't'),
    (0.3, 'n', 'A'),
    (0.2, 's', 'B'),
    (0.0, 's', 'D'),
)

# Stamp bitmaps use palette glyphs directly; '.' is transparent.
STAMPS: dict[str, tuple[str, ...]] = {
    'heart': ('LL.LL', 'LMLLL', 'LLLLL', '.LLL.', '..L..'),
    'heart_small': ('L.L', 'LLL', '.L.'),
    'spark5': ('..c..', '..C..', 'cCwCc', '..C..', '..c..'),
    'spark3': ('.c.', 'cCc', '.c.'),
    'spark1': ('C',),
    'exclaim': ('cc', 'cc', 'cc', 'cc', '..', 'cc'),
    'question': ('.cc.', 'c..c', '...c', '..c.', '.c..', '....', '.c..'),
    'z_big': ('cccc', '..c.', '.c..', 'cccc'),
    'z_small': ('ccc', '.c.', 'ccc'),
    'dot': ('c',),
    'dot_big': ('cc', 'cc'),
    'drop': ('q', 'Q'),
    'icicle': ('f', 'C', 'c'),
    'icicle_long': ('f', 'f', 'C', 'C', 'c'),
    'cloud': ('.bdd.', 'bdeeb', 'abdda'),
    'flake': ('Q',),
    'bulb': ('.uUu.', 'uUUUu', 'uUUUu', '.uUu.', '..v..', '..k..'),
    'ray_up': ('u', 'u'),
    'ray_side': ('uu',),
    'steam': ('n', 'm'),
    'puddle': ('qQQQq', '.qqq.'),
    'frost_spike': ('.f.', 'fCf', 'fff'),
    'anger': ('r.r', '.r.', 'r.r'),
    'bubble_small': ('.Q.', 'Q.Q', '.Q.'),
    'bubble': ('.QQ.', 'Qw.Q', 'Q..Q', '.QQ.'),
}


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_offset_x: float = 0.0
    body_offset_y: float = 0.0
    head_offset_x: float = 0.0
    head_offset_y: float = 0.0
    breath: float = 0.0  # 0..1, belly swell
    squash: float = 0.0  # +: body flatter and wider
    eye_left: str = 'open'
    eye_right: str = 'open'
    eye_look_x: int = 0
    eye_look_y: int = 0
    brow: str = ''  # '', 'angry', 'sad', 'raised'
    beak_open: int = 0
    wings: str = 'folded'  # 'folded' or 'spread'
    wing_raise: float = 0.0  # folded wings lift away from the body (px)
    wing_angle: float = 0.0  # spread: degrees above horizontal
    wing_span: float = 9.0
    wing_chord: float = 8.0
    wing_sweep: float = 0.0
    feet: bool = True
    left_foot_step: float = 0.0
    right_foot_step: float = 0.0
    left_foot_lift: int = 0
    right_foot_lift: int = 0
    shadow: float = 1.0
    shadow_offset_x: float = 0.0
    tail_swing: float = 0.0
    tail_lift: float = 0.0
    crystal: float = 0.0  # crown shard height change in px
    bristle: float = 0.0  # crown shards splay outward (px)
    fog_age: int = -1  # frames since the exhale began (0..6 visible), -1 none
    fog_scale: float = 1.0
    stamps: tuple[tuple[str, int, int], ...] = ()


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

    def stamp(self, *, name: str, x: int, y: int) -> None:
        """Paint a named stamp bitmap with its top-left near (x, y), kept inside the margin."""
        height = len(STAMPS[name])
        width = len(STAMPS[name][0])
        low, high = self.grid.low, self.grid.high
        left = max(low + STAMP_MARGIN, min(x, high - STAMP_MARGIN - width))
        top = max(low + STAMP_MARGIN, min(y, high - STAMP_MARGIN - height))
        for row_index, row in enumerate(STAMPS[name]):
            for column, glyph in enumerate(row):
                if glyph != '.':
                    self.paint(x=left + column, y=top + row_index, glyph=glyph)

    def outline(self) -> None:
        """Paint every empty pixel next to a solid one (soft glyphs are not solid)."""
        marks = [
            (x, y)
            for x, y in self.grid.cells()
            if self.grid.get(x=x, y=y) == KEY
            and any(
                self.get(x=x + step_x, y=y + step_y) != KEY
                and self.get(x=x + step_x, y=y + step_y) not in SOFT_GLYPHS
                for step_x, step_y in ((-1, 0), (1, 0), (0, -1), (0, 1))
            )
        ]
        for x, y in marks:
            self.grid.set(x=x, y=y, glyph='o')


class Ellipsoid(BaseModel):
    """A shaded ellipsoid: its center on screen and its two screen radii."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center: Point
    radius_x: float
    radius_y: float


class Sample(BaseModel):
    """One pixel of an ellipsoid: where it is, its surface normal, its shade and its azimuth."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    x: int
    y: int
    normal_x: float
    normal_y: float
    normal_z: float
    level: int
    azimuth: float
    forward: float


def shade_level(*, normal_x: float, normal_y: float, normal_z: float) -> int:
    """Return the shade (0 darkest to 4 lightest) of a surface normal lit from the upper left.

    Returns:
        The shade level.

    """
    dot = LIGHT[0] * normal_x + LIGHT[1] * normal_y + LIGHT[2] * normal_z
    level = sum(dot >= threshold for threshold in SHADE_THRESHOLDS)
    if normal_x * normal_x + normal_y * normal_y > RIM_DISTANCE and (
        normal_x > RIM_RIGHT or normal_y > RIM_BOTTOM
    ):
        level = max(0, level - 1)
    return level


def is_bar(*, azimuth: float, row: int, percent: int) -> bool:
    """Return whether the barring covers this pixel (bars stagger by column and row).

    Returns:
        True for a bar pixel.

    """
    column = math.floor((azimuth + 180.0) / 15.0)
    if (row + (column & 1)) % 4 != 0:
        return False
    return (column * 37 + (row // 4) * 61 + 11) % 100 < percent


def world_axes(*, normal_x: float, normal_z: float, yaw: float) -> tuple[float, float]:
    """Return a surface normal's (forward, lateral) components in the owl's own frame.

    Returns:
        The forward and lateral components.

    """
    radians = math.radians(yaw)
    forward = normal_x * math.sin(radians) + normal_z * math.cos(radians)
    lateral = normal_x * math.cos(radians) - normal_z * math.sin(radians)
    return forward, lateral


def project(
    *, ellipsoid: Ellipsoid, yaw: float, azimuth: float, elevation: float
) -> tuple[float, float, float]:
    """Return the screen position and depth (toward the viewer) of a point on an ellipsoid.

    Returns:
        The screen x, the screen y and the depth.

    """
    center_x, center_y = ellipsoid.center
    radians = math.radians(yaw)
    azimuth_radians = math.radians(azimuth)
    elevation_radians = math.radians(elevation)
    forward = math.cos(elevation_radians) * math.cos(azimuth_radians)
    lateral = math.cos(elevation_radians) * math.sin(azimuth_radians)
    world_x = forward * math.sin(radians) + lateral * math.cos(radians)
    depth = forward * math.cos(radians) - lateral * math.sin(radians)
    return (
        center_x + ellipsoid.radius_x * world_x,
        center_y + ellipsoid.radius_y * math.sin(elevation_radians),
        depth,
    )


def ellipsoid_samples(*, ellipsoid: Ellipsoid, yaw: float) -> Iterator[Sample]:
    """Yield every pixel of an ellipsoid with its surface normal, shade and azimuth.

    Yields:
        One sample per covered pixel, row by row.

    """
    center_x, center_y = ellipsoid.center
    radius_x = ellipsoid.radius_x
    radius_y = ellipsoid.radius_y
    for y in range(math.floor(center_y - radius_y) - 1, math.ceil(center_y + radius_y) + 2):
        for x in range(math.floor(center_x - radius_x) - 1, math.ceil(center_x + radius_x) + 2):
            normal_x = (x + 0.5 - center_x) / radius_x
            normal_y = (y + 0.5 - center_y) / radius_y
            distance = normal_x * normal_x + normal_y * normal_y
            if distance > 1.0:
                continue
            normal_z = math.sqrt(1.0 - distance)
            forward, lateral = world_axes(normal_x=normal_x, normal_z=normal_z, yaw=yaw)
            yield Sample(
                x=x,
                y=y,
                normal_x=normal_x,
                normal_y=normal_y,
                normal_z=normal_z,
                level=shade_level(normal_x=normal_x, normal_y=normal_y, normal_z=normal_z),
                azimuth=math.degrees(math.atan2(lateral, forward)),
                forward=forward,
            )


def feather_or_bar(*, level: int, azimuth: float, row: int, percent: int) -> str:
    """Return the feather glyph of a shade, or its barring glyph where a bar falls.

    Returns:
        The glyph.

    """
    return BAR[level] if is_bar(azimuth=azimuth, row=row, percent=percent) else FEATHER[level]


# ---------------------------------------------------------------------------------- eyes
def open_eye(*, pupil_x: int, pupil_y: int) -> tuple[str, ...]:
    """Return the open eye with its pupil moved by (pupil_x, pupil_y).

    Returns:
        The eye's rows.

    """
    rows = [list('.yy.'), list('yyyy'), list('yyyy'), list('.yy.')]
    rows[0][1] = 'w'
    column = max(0, min(2, 1 + pupil_x))
    row = max(0, min(2, 1 + pupil_y))
    for pupil_row in (0, 1):
        for pupil_column in (0, 1):
            rows[row + pupil_row][column + pupil_column] = 'p'
    rows[3][1] = 'Y'
    rows[3][2] = 'Y'
    return tuple(''.join(eye_row) for eye_row in rows)


EYE_FIXED: Final[dict[str, tuple[str, ...]]] = {
    'wide': ('.yyy.', 'ywyyy', 'yyppy', 'yyppy', '.yyy.'),
    'happy': ('....', '.oo.', 'o..o', '....'),
    'squeeze': ('....', 'o..o', '.oo.', '....'),
    'closed': ('....', '....', 'oooo', '....'),
    'half': ('....', 'oooo', 'yppy', '.YY.'),
    'love': ('LL.LL', 'LMLLL', 'LLLLL', '.LLL.', '..L..'),
    'glow': ('.cc.', 'cCCc', 'cCCc', '.cc.'),
}


def eye_bitmap(*, state: str, look_x: int, look_y: int) -> tuple[str, ...]:
    """Return an eye's rows for its state ('open' follows the look direction).

    Returns:
        The eye's rows.

    """
    if state == 'open':
        return open_eye(pupil_x=look_x, pupil_y=look_y)
    return EYE_FIXED[state]


# ---------------------------------------------------------------------------------- parts
def draw_shadow(*, canvas: Canvas, pose: Pose) -> None:
    """Draw the two-row ground shadow, under everything."""
    if pose.shadow <= 0:
        return
    half_width = 7.5 * (0.6 + 0.4 * pose.shadow)
    center = 16.0 + pose.shadow_offset_x + pose.body_offset_x * 0.5
    for row_y, glyph, scale in SHADOW_ROWS:
        reach = half_width * scale
        for x in range(math.floor(center - reach), math.ceil(center + reach) + 1):
            if abs(x + 0.5 - center) <= reach:
                canvas.paint(x=x, y=row_y, glyph=glyph, only_empty=True)


def draw_feet(*, canvas: Canvas, pose: Pose, yaw: float) -> None:
    """Draw both feathered feet, stepping and lifting with the pose."""
    radians = math.radians(yaw)
    for side, step, lift in (
        (1, pose.left_foot_step, pose.left_foot_lift),
        (-1, pose.right_foot_step, pose.right_foot_lift),
    ):
        x = 16.0 + pose.body_offset_x + side * 3.7 * math.cos(radians) + step * math.sin(radians)
        y = 28.0 + TILT * (-side * 3.7 * math.sin(radians)) + TILT * step * math.cos(radians) - lift
        left = round(x - 1.5)
        top = min(round(y - 1), FOOT_TOP_LIMIT)
        for row_offset, glyph_row in enumerate(FOOT_ROWS):
            for column in range(FOOT_WIDTH):
                canvas.paint(x=left + column, y=top + row_offset, glyph=glyph_row[column])
        canvas.paint(x=left, y=top + 2, glyph='j')
        canvas.paint(x=left + 2, y=top + 2, glyph='j')


def tail_glyph(*, level: int, row: int, progress: float, offset: float, half: float) -> str:
    """Return the glyph of one tail pixel (the tip turns icy; a crystal-wide tail glows).

    Returns:
        The glyph.

    """
    if progress > TAIL_TIP_START:
        return 'C' if offset < TAIL_TIP_CORE_WIDTH and half > TAIL_WIDE_HALF else 'f'
    return BAR[level - 1] if row % 4 == TAIL_BAR_ROW else FEATHER[level]


def draw_tail(*, canvas: Canvas, pose: Pose, yaw: float) -> None:
    """Draw the tail fanning out behind or in front of the body."""
    radians = math.radians(yaw)
    body_y = BODY_CENTER_Y + pose.body_offset_y
    center_x = 16.0 + pose.body_offset_x
    tip_x = center_x - math.sin(radians) * 8.0 + pose.tail_swing
    tip_y = body_y + 8.0 - pose.tail_lift * 1.3 - abs(math.sin(radians)) * 1.0
    root_x = center_x - math.sin(radians) * 3.0
    root_y = body_y + 4.0
    half = 1.4 + 1.6 * abs(math.cos(radians))
    steps = 14
    for step in range(steps + 1):
        progress = step / steps
        strand_x = root_x + (tip_x - root_x) * progress
        strand_y = root_y + (tip_y - root_y) * progress
        width = half * (1.0 - 0.25 * progress)
        for x in range(math.floor(strand_x - width), math.ceil(strand_x + width) + 1):
            if abs(x + 0.5 - strand_x) > width:
                continue
            canvas.paint(
                x=x,
                y=round(strand_y),
                glyph=tail_glyph(
                    level=3 if x + 0.5 < strand_x else 2,
                    row=int(progress * 12),
                    progress=progress,
                    offset=abs(x + 0.5 - strand_x),
                    half=half,
                ),
            )
    if half > TAIL_CRYSTAL_HALF:
        canvas.paint(x=round(tip_x), y=round(tip_y), glyph='c')


def draw_body(*, canvas: Canvas, pose: Pose, yaw: float) -> None:
    """Draw the round body with its sparse barring and the snowflake mark."""
    center_x = BODY_CENTER_X + pose.body_offset_x
    radius_y = BODY_RY * (1.0 - 0.1 * pose.squash) + 1.4 * pose.breath
    radius_x = BODY_RX * (1.0 + 0.1 * pose.squash) + 1.1 * pose.breath
    center_y = BODY_CENTER_Y + pose.body_offset_y + (0.4 * pose.squash * 3.0) - 1.1 * pose.breath
    ellipsoid = Ellipsoid(center=(center_x, center_y), radius_x=radius_x, radius_y=radius_y)
    for sample in ellipsoid_samples(ellipsoid=ellipsoid, yaw=yaw):
        percent = (
            BODY_FRONT_BAR_PERCENT if sample.forward > BODY_FRONT_FORWARD else BODY_SIDE_BAR_PERCENT
        )
        canvas.paint(
            x=sample.x,
            y=sample.y,
            glyph=feather_or_bar(
                level=sample.level, azimuth=sample.azimuth, row=sample.y, percent=percent
            ),
        )
    for azimuth, elevation in SNOWFLAKE_MARKS:
        screen_x, screen_y, depth = project(
            ellipsoid=ellipsoid, yaw=yaw, azimuth=azimuth, elevation=elevation
        )
        if depth > SNOWFLAKE_DEPTH:
            x, y = round(screen_x - 0.5), round(screen_y - 0.5)
            canvas.paint(x=x, y=y, glyph='c')
            for step_x, step_y in CROSS_STEPS:
                canvas.paint(x=x + step_x, y=y + step_y, glyph='C')


def folded_wing_glyph(*, x: int, y: int, normal_x: float, normal_y: float, distance: float) -> str:
    """Return the glyph of one folded-wing pixel: scalloped tips, barring, shaded feathers.

    Returns:
        The glyph.

    """
    normal_z = math.sqrt(max(0.0, 1.0 - distance))
    level = shade_level(normal_x=normal_x, normal_y=normal_y, normal_z=normal_z)
    edge = distance > WING_EDGE_DISTANCE
    if edge:
        level = max(0, level - 2)
    if normal_y > WING_TIP_ROW and x % 2 == 0 and (1.0 - distance) < WING_TIP_DEPTH:
        return 'f'
    if (
        not edge
        and (y + (x // 3)) % 3 == 1
        and normal_y > WING_BARRING_TOP
        and (x * 7 + y * 3) % 5 < WING_BARRING_CUTOFF
    ):
        return BAR[level]
    return FEATHER[level]


def draw_folded_wing(*, canvas: Canvas, pose: Pose, yaw: float, side: int) -> None:
    """Draw one folded wing (side 1 or -1), lifted by the pose."""
    radians = math.radians(yaw)
    back_factor = max(0.0, -math.cos(radians))
    center_x = (
        BODY_CENTER_X
        + pose.body_offset_x
        + side * (0.9 - 0.22 * back_factor) * (BODY_RX + 1.1 * pose.breath) * math.cos(radians)
        - 2.2 * math.sin(radians) * 0.8
    )
    center_y = BODY_CENTER_Y + pose.body_offset_y + 0.8 - pose.wing_raise * 0.5 - 1.0 * pose.breath
    radius_x = 2.5 + 2.6 * abs(math.sin(radians)) + 1.6 * back_factor
    radius_y = 7.0 + 0.6 * back_factor
    center_x += side * pose.wing_raise * 0.9 * math.cos(radians)
    for y in range(math.floor(center_y - radius_y) - 1, math.ceil(center_y + radius_y) + 2):
        for x in range(math.floor(center_x - radius_x) - 1, math.ceil(center_x + radius_x) + 2):
            normal_x = (x + 0.5 - center_x) / radius_x
            normal_y = (y + 0.5 - center_y) / radius_y
            scallop = 0.9 if (x % 2 == 0 and normal_y > 0) else 1.0
            distance = normal_x * normal_x + (normal_y / scallop) ** 2
            if distance > 1.0:
                continue
            canvas.paint(
                x=x,
                y=y,
                glyph=folded_wing_glyph(
                    x=x, y=y, normal_x=normal_x, normal_y=normal_y, distance=distance
                ),
            )


def wing_visible_behind(*, side: int, yaw: float) -> bool:
    """Return whether a wing is turned far enough away to be drawn behind the body.

    Returns:
        True when the wing belongs behind the body.
    """
    return (
        -side * math.sin(math.radians(yaw)) < WING_BEHIND_FORWARD
        and math.cos(math.radians(yaw)) > WING_BEHIND_COSINE
    )


class SpreadWing(BaseModel):
    """A spread wing's geometry for one pose and direction (side 1 or -1)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    side: int
    radians: float
    angle: float
    span: float
    chord: float
    sweep: float
    base_x: float
    base_y: float


def spread_wing(*, pose: Pose, yaw: float, side: int) -> SpreadWing:
    """Return the geometry of a spread wing: its angle, span and chord, foreshortened by the yaw.

    Returns:
        The wing.

    """
    radians = math.radians(yaw)
    raised = (
        pose.wing_angle * (1.0 - 0.45 * abs(math.sin(radians)))
        if pose.wing_angle > 0
        else pose.wing_angle
    )
    return SpreadWing(
        side=side,
        radians=radians,
        angle=math.radians(raised),
        span=pose.wing_span * (1.0 + 0.2 * abs(math.sin(radians))),
        chord=pose.wing_chord * (1.0 + 0.1 * abs(math.sin(radians))),
        sweep=pose.wing_sweep,
        base_x=16.0 + pose.body_offset_x,
        base_y=BODY_CENTER_Y + pose.body_offset_y - 3.5,
    )


def spread_wing_pixel(*, wing: SpreadWing, span_offset: float, chord_offset: float) -> Cell:
    """Return the pixel of a point on a spread wing, a distance along its span and across its chord.

    Returns:
        The pixel's column and row.

    """
    radians = wing.radians
    angle = wing.angle
    span_fraction = span_offset / wing.span
    lateral = wing.side * (
        5.2 + span_offset * math.cos(angle) + chord_offset * math.sin(angle) * 0.35
    )
    up = (
        wing.base_y
        - span_offset * math.sin(angle)
        + chord_offset
        * (
            0.95 * math.cos(angle) * math.cos(radians) ** 2
            + 0.3 * abs(math.cos(angle)) * abs(math.cos(radians))
            - 0.6 * math.sin(radians) ** 2
        )
    )
    forward = (
        1.6
        - (0.3 + 0.8 * abs(math.sin(radians))) * chord_offset
        - (wing.sweep + 0.8 * abs(math.sin(radians))) * span_fraction
    )
    world_x = forward * math.sin(radians) + lateral * math.cos(radians)
    return (
        round(wing.base_x + world_x - 0.5),
        round(up - WING_TILT * lateral * math.sin(radians) - 0.5),
    )


def spread_wing_cells(*, wing: SpreadWing) -> dict[Cell, tuple[float, float]]:
    """Sample a spread wing across its span and chord.

    Returns:
        Each covered pixel with its (span fraction, chord fraction).

    """
    cells: dict[Cell, tuple[float, float]] = {}
    span_offset = 0.0
    while span_offset <= wing.span + 0.01:
        span_fraction = span_offset / wing.span
        feather_cut = 1.0 - 0.16 * (int(span_offset * 1.3) % 2)
        chord_here = wing.chord * (1.0 - 0.38 * span_fraction) * feather_cut + 1.0
        chord_offset = 0.0
        while chord_offset <= chord_here:
            cell = spread_wing_pixel(wing=wing, span_offset=span_offset, chord_offset=chord_offset)
            cells[cell] = (span_fraction, chord_offset / chord_here)
            chord_offset += 0.3
        span_offset += 0.3
    return cells


def spread_wing_glyph(*, fraction: float, across: float, edge: bool, span: float) -> str:
    """Return the glyph of one spread-wing pixel: the outer feathers' edge, the banded body.

    Returns:
        The glyph.

    """
    band = int(fraction * span / 1.2) % 2
    if edge:
        if across > SPREAD_TIP_ACROSS and int(fraction * 10) % SPREAD_TIP_PERIOD == 0:
            return 'C'
        return 'b' if across > SPREAD_EDGE_ACROSS else 'a'
    if across < SPREAD_LEADING_ACROSS:
        return '4' if band else '3'
    if across > SPREAD_TRAILING_ACROSS:
        return 'd' if band else 'b'
    return 'e' if band else 'd'


def draw_spread_wing(*, canvas: Canvas, pose: Pose, yaw: float, side: int) -> None:
    """Draw one spread wing (side 1 or -1), raised by the pose's wing angle."""
    wing = spread_wing(pose=pose, yaw=yaw, side=side)
    cells = spread_wing_cells(wing=wing)
    for (x, y), (fraction, across) in cells.items():
        edge = any((x + step_x, y + step_y) not in cells for step_x, step_y in CROSS_STEPS)
        canvas.paint(
            x=x,
            y=y,
            glyph=spread_wing_glyph(fraction=fraction, across=across, edge=edge, span=wing.span),
        )


def draw_beak(*, canvas: Canvas, pose: Pose, head: Ellipsoid, yaw: float) -> None:
    """Draw the beak, open or closed, narrower the more the head turns away."""
    center = head.center
    beak_ellipsoid = Ellipsoid(center=center, radius_x=head.radius_x * 1.04, radius_y=head.radius_y)
    beak_x, beak_y, depth = project(ellipsoid=beak_ellipsoid, yaw=yaw, azimuth=0.0, elevation=14.0)
    if depth <= BEAK_HIDDEN_DEPTH:
        return
    sign = 1 if math.sin(math.radians(yaw)) > 0 else -1
    width = 2 + round(1.5 * (1.0 - max(depth, 0.0)))
    left = (
        round(beak_x - width / 2.0)
        if depth > BEAK_FRONT_DEPTH
        else round(beak_x - 0.5) + (0 if sign > 0 else -(width - 1))
    )
    top = round(beak_y - 0.5)
    for column in range(width):
        canvas.paint(x=left + column, y=top, glyph='K' if column == 0 else 'k')
        canvas.paint(x=left + column, y=top + 1, glyph='k')
    if pose.beak_open:
        for column in range(width):
            canvas.paint(x=left + column, y=top + 2, glyph='p')
            canvas.paint(x=left + column, y=top + 3, glyph='k')


def brow_offset(*, brow: str, index: int, inner: int) -> int:
    """Return how far one brow pixel sits above its eye.

    Returns:
        The vertical offset, in pixels.

    """
    toward_face = index if inner > 0 else 2 - index
    if brow == 'angry':
        return -4 + toward_face
    if brow == 'sad':
        return -2 - toward_face
    return -4


def draw_eyes(*, canvas: Canvas, pose: Pose, head: Ellipsoid, yaw: float) -> None:
    """Draw both eyes and their brows, each scaled by how far it faces the viewer."""
    for side, state in ((-1, pose.eye_left), (1, pose.eye_right)):
        eye_x, eye_y, depth = project(ellipsoid=head, yaw=yaw, azimuth=side * 26.0, elevation=2.0)
        if depth < EYE_HIDDEN_DEPTH:
            continue
        bitmap = eye_bitmap(state=state, look_x=pose.eye_look_x, look_y=pose.eye_look_y)
        scale = max(depth, EYE_MINIMUM_SCALE)
        width = len(bitmap[0])
        for row_index, row in enumerate(bitmap):
            for column_index, glyph in enumerate(row):
                if glyph == '.':
                    continue
                canvas.paint(
                    x=round(eye_x + (column_index - (width - 1) / 2.0) * scale - 0.5),
                    y=round(eye_y - 0.5) + row_index - 2,
                    glyph=glyph,
                )
        if pose.brow and depth > BROW_DEPTH:
            for index in range(3):
                inner = side * -1  # direction toward the face center on screen
                canvas.paint(
                    x=round(eye_x - 0.5 + (index - 1) * scale * 1.3),
                    y=round(eye_y - 0.5) + brow_offset(brow=pose.brow, index=index, inner=inner),
                    glyph='o',
                )


def draw_crown(*, canvas: Canvas, pose: Pose, head: Ellipsoid, yaw: float) -> None:
    """Draw the three ice-crystal shards on the crown, splayed by the pose's bristle."""
    for azimuth, height in ((-48.0, 2), (0.0, 3), (48.0, 2)):
        shard_x, shard_y, _ = project(ellipsoid=head, yaw=yaw, azimuth=azimuth, elevation=-66.0)
        splay = pose.bristle * (azimuth / 48.0)
        x = round(shard_x - 0.5 + splay)
        top = round(shard_y - 0.5) - 1
        total = max(1, min(height + round(pose.crystal), top - 1))
        for index in range(total):
            glyph = 'c' if index == total - 1 else 'C' if index == total - 2 else 'e'
            canvas.paint(x=x, y=top - index, glyph=glyph)


def draw_head(*, canvas: Canvas, pose: Pose, yaw: float) -> None:
    """Draw the head: feathers, beak, eyes with brows, and the crown shards."""
    center_x = HEAD_CENTER_X + pose.body_offset_x + pose.head_offset_x
    center_y = (
        HEAD_CENTER_Y
        + pose.body_offset_y
        + pose.head_offset_y
        + 0.4 * pose.squash * 3.0
        - 1.2 * pose.breath
    )
    radius = HEAD_R + 0.15 * pose.squash
    head = Ellipsoid(center=(center_x, center_y), radius_x=radius, radius_y=radius)
    for sample in ellipsoid_samples(ellipsoid=head, yaw=yaw):
        level = sample.level
        if sample.normal_y > HEAD_LOW_NORMAL_Y:
            level = max(0, level - 1)
        if sample.normal_y < HEAD_HIGH_NORMAL_Y or sample.forward < 0.0:
            percent = HEAD_BACK_BAR_PERCENT if sample.forward < 0 else HEAD_TOP_BAR_PERCENT
            glyph = feather_or_bar(
                level=level, azimuth=sample.azimuth, row=sample.y, percent=percent
            )
        else:
            glyph = FEATHER[level]
        canvas.paint(x=sample.x, y=sample.y, glyph=glyph)
    draw_beak(canvas=canvas, pose=pose, head=head, yaw=yaw)
    draw_eyes(canvas=canvas, pose=pose, head=head, yaw=yaw)
    draw_crown(canvas=canvas, pose=pose, head=head, yaw=yaw)


def fog_noise(*, x: int, y: int, age: int) -> float:
    """Return a repeatable pseudo-random value in -0.5..0.5 for a fog pixel.

    Returns:
        The noise.

    """
    return ((x * 73 + y * 151 + age * 37) % 17) / 17.0 - 0.5


class FogPlume(BaseModel):
    """Where the breath cloud starts and how it drifts."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    origin: Point
    drift_x: float
    rise_gain: float
    scale: float
    back_view: bool


def fog_plume(*, pose: Pose, yaw: float) -> FogPlume:
    """Return where the breath leaves the owl: the beak, or past the head from behind.

    Returns:
        The plume.

    """
    radians = math.radians(yaw)
    center_x = HEAD_CENTER_X + pose.body_offset_x + pose.head_offset_x
    center_y = HEAD_CENTER_Y + pose.body_offset_y + pose.head_offset_y - 1.2 * pose.breath
    head_beak = Ellipsoid(center=(center_x, center_y), radius_x=HEAD_R * 1.04, radius_y=HEAD_R)
    beak_x, beak_y, depth = project(ellipsoid=head_beak, yaw=yaw, azimuth=0.0, elevation=14.0)
    facing = math.sin(radians)
    if depth < BEAK_HIDDEN_DEPTH:
        # beak hidden: a wisp rises past the head on the side the owl faces (right when facing
        # straight away)
        side = 1.0 if facing >= FOG_BACK_FACING else -1.0
        return FogPlume(
            origin=(center_x + side * 5.6, center_y - 5.0),
            drift_x=side * 0.7,
            rise_gain=1.3,
            scale=0.8 * pose.fog_scale,
            back_view=True,
        )
    # facing the viewer: drift outward to the right
    return FogPlume(
        origin=(beak_x + (1.2 * facing), beak_y + 0.4),
        drift_x=facing if abs(facing) >= FOG_SIDE_FACING else 1.0,
        rise_gain=1.0,
        scale=1.0 * pose.fog_scale,
        back_view=False,
    )


def fog_glyph(*, density: float, white: bool) -> str:
    """Return the translucent fog glyph for a density (white, or the pale ice blue tint).

    Returns:
        The glyph.

    """
    for threshold, white_glyph, tinted_glyph in FOG_GLYPHS_BY_DENSITY[:-1]:
        if density >= threshold:
            return white_glyph if white else tinted_glyph
    _, white_glyph, tinted_glyph = FOG_GLYPHS_BY_DENSITY[-1]
    return white_glyph if white else tinted_glyph


def fog_puffs(*, pose: Pose, yaw: float) -> list[tuple[float, float, float, float]]:
    """Return the drifting, growing gaussian puffs of the breath cloud for the pose's fog age.

    Returns:
        Each puff's center x, center y, weight and spread.

    """
    age = pose.fog_age
    radians = math.radians(yaw)
    facing = math.sin(radians)
    plume = fog_plume(pose=pose, yaw=yaw)
    origin_x, origin_y = plume.origin
    amplitude = FOG_AMPLITUDES[age] * plume.scale
    sigma = 1.3 + 0.37 * age
    travel_distance = 2.2 if abs(facing) >= FOG_SIDE_FACING or plume.back_view else 6.6
    travel = travel_distance * (1.0 - math.exp(-age / 2.2))
    rise = 1.0 * age * plume.rise_gain
    toward_viewer = 0.5 * max(0.0, math.cos(radians)) * travel
    return [
        (
            origin_x + plume.drift_x * travel * drift_share,
            origin_y - rise * rise_share + toward_viewer * drift_share,
            amplitude * weight,
            sigma * (0.75 + 0.25 * drift_share),
        )
        for drift_share, rise_share, weight in FOG_PUFFS
    ]


def fog_density(
    *, x: int, y: int, age: int, puffs: list[tuple[float, float, float, float]]
) -> float:
    """Return the breath cloud's density at a pixel: the puffs plus noise, faded at the frame edge.

    Returns:
        The density.

    """
    density = 0.0
    for puff_x, puff_y, weight, spread in puffs:
        distance_squared = (x + 0.5 - puff_x) ** 2 + (y + 0.5 - puff_y) ** 2
        density += weight * 1.15 * math.exp(-distance_squared / (2.0 * spread * spread))
    density += 0.16 * fog_noise(x=x, y=y, age=age) * min(1.0, density * 2.0)
    density *= max(
        0.0, min(1.0, (x - 1.5) / 1.6, (30.5 - x) / 1.6, (y - 1.5) / 1.6, (30.5 - y) / 1.6)
    )
    return density


def draw_fog(*, canvas: Canvas, pose: Pose, yaw: float) -> None:
    """A cold-morning breath cloud with per-pixel alpha: dense near the beak, wispy at the edges.

    Soft density (a few drifting, growing gaussian puffs plus a little noise) is quantised to the
    translucent fog glyphs. The cloud never replaces the outline or the owl, except that a dense
    patch over the white body is tinted pale ice blue (a translucent pixel over the body would
    punch a hole through it).
    """
    age = pose.fog_age
    if age < 0 or age > FOG_LAST_AGE:
        return
    puffs = fog_puffs(pose=pose, yaw=yaw)
    for y in range(2, 30):
        for x in range(2, 30):
            density = fog_density(x=x, y=y, age=age, puffs=puffs)
            if density < FOG_MINIMUM_DENSITY:
                continue
            existing = canvas.get(x=x, y=y)
            if existing != KEY and existing not in SOFT_GLYPHS:
                if (
                    density > FOG_SOLID_DENSITY
                    and existing in FEATHER + BAR
                    and existing not in '123'
                ):
                    canvas.paint(x=x, y=y, glyph='f' if existing in '45' else existing)
                continue
            canvas.paint(x=x, y=y, glyph=fog_glyph(density=density, white=(x * 3 + y * 5) % 3 != 0))


def wing_sides(*, pose: Pose, yaw: float) -> tuple[list[int], list[int]]:
    """Split the two wing sides into those drawn behind the body and those in front.

    Returns:
        The sides behind the body and the sides in front of it.

    """
    radians = math.radians(yaw)
    sides = (1, -1)
    if pose.wings == 'spread':
        behind = [side for side in sides if wing_visible_behind(side=side, yaw=yaw)]
    else:
        behind = [
            side
            for side in sides
            if wing_visible_behind(side=side, yaw=yaw)
            and -side * math.sin(radians) < FOLDED_BEHIND_FORWARD
        ]
    return behind, [side for side in sides if side not in behind]


def draw_wing(*, canvas: Canvas, pose: Pose, yaw: float, side: int) -> None:
    """Draw one wing, spread or folded as the pose says."""
    if pose.wings == 'spread':
        draw_spread_wing(canvas=canvas, pose=pose, yaw=yaw, side=side)
    else:
        draw_folded_wing(canvas=canvas, pose=pose, yaw=yaw, side=side)


def owl_rows(direction: str, pose: Pose) -> list[str]:
    """Render the owl facing a direction in a pose.

    Returns:
        32 rows of 32 palette glyphs.

    """
    yaw = YAW[direction]
    radians = math.radians(yaw)
    # Framing: side views sit a little toward the back of the frame so the breath cloud has room
    # in front.
    if pose.wings == 'folded':
        pose = pose.model_copy(
            update={'body_offset_x': pose.body_offset_x - FRAMING_SHIFT * math.sin(radians)}
        )
    canvas = Canvas()
    draw_shadow(canvas=canvas, pose=pose)
    tail_in_front = math.cos(radians) < TAIL_FRONT_COSINE
    behind, front = wing_sides(pose=pose, yaw=yaw)
    for side in behind:
        draw_wing(canvas=canvas, pose=pose, yaw=yaw, side=side)
    if not tail_in_front:
        draw_tail(canvas=canvas, pose=pose, yaw=yaw)
    if pose.feet:
        draw_feet(canvas=canvas, pose=pose, yaw=yaw)
    draw_body(canvas=canvas, pose=pose, yaw=yaw)
    for side in front:
        draw_wing(canvas=canvas, pose=pose, yaw=yaw, side=side)
    if tail_in_front:
        draw_tail(canvas=canvas, pose=pose, yaw=yaw)
    draw_head(canvas=canvas, pose=pose, yaw=yaw)
    for name, x, y in pose.stamps:
        canvas.stamp(name=name, x=x, y=y)
    canvas.outline()
    draw_fog(canvas=canvas, pose=pose, yaw=yaw)
    return canvas.rows()
