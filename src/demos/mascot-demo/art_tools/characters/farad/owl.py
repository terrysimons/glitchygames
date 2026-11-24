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

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Facing angle in degrees. 0 faces the viewer; +90 faces screen right (east); 180 faces away.
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}
KEY = '@'

PALETTE: dict[str, tuple[int, int, int, int]] = {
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
}

SLEEVE = '12345'
DISC = 'abef'
ALUMINUM = 'yYZwW'
STRIPE = 'mlL'
WING = 'kKnN'

# --- can geometry (pixels) ---
CENTER_X = 16.0
TOP_Y = 8.0  # center of the top ellipse
RADIUS = 7.5
TILT_Y = 3.3  # vertical radius of the rim ellipse (camera looks down)
HEIGHT = 16.0  # side height from the top rim to the bottom rim
GROOVE = (9.0, 10.0)  # the bead ring that separates head from belly
BAR_TOP = 10.8
BAR_CELLS = 4
RIM_START = 15.0
EYE_AZIMUTH = 29.0
EYE_CENTER_HEIGHT = 4.4
EYE_RADIUS_X = 2.9
EYE_RADIUS_Y = 2.95
DISC_CENTER_HEIGHT = 4.4
DISC_HALF_HEIGHT = 4.5
DISC_HALF_WIDTH = 7.2


class Canvas:
    """A 32x32 grid of glyphs. Out-of-range writes are ignored."""

    def __init__(self) -> None:
        self.grid = [[KEY] * SIZE for _ in range(SIZE)]

    def get(self, x: int, y: int) -> str:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            return self.grid[y][x]
        return KEY

    def set(self, x: int, y: int, glyph: str, *, only_empty: bool = False) -> None:
        if 0 <= x < SIZE and 0 <= y < SIZE and (not only_empty or self.grid[y][x] == KEY):
            self.grid[y][x] = glyph

    def rows(self) -> list[str]:
        return [''.join(row) for row in self.grid]

    def line(self, x0: int, y0: int, x1: int, y1: int, glyph: str) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for step in range(steps + 1):
            self.set(
                round(x0 + (x1 - x0) * step / steps), round(y0 + (y1 - y0) * step / steps), glyph
            )

    def bitmap(
        self, rows: list[str], x: int, y: int, *, clip: set[tuple[int, int]] | None = None
    ) -> None:
        """Stamp rows of glyphs with top-left at (x, y); '.' is transparent."""
        for row_index, row in enumerate(rows):
            for column, glyph in enumerate(row):
                if glyph != '.' and (clip is None or (x + column, y + row_index) in clip):
                    self.set(x + column, y + row_index, glyph)

    def outline(self, glyph: str = 'o') -> None:
        solid = {
            (x, y)
            for y in range(SIZE)
            for x in range(SIZE)
            if self.grid[y][x] != KEY and self.grid[y][x] not in SOFT_GLYPHS
        }
        for y in range(SIZE):
            for x in range(SIZE):
                if self.grid[y][x] == KEY and any(
                    (x + dx, y + dy) in solid for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                ):
                    self.grid[y][x] = glyph


# Soft glyphs are not part of the silhouette: no outline is drawn around them.
SOFT_GLYPHS = frozenset('zx')

# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------
PITCH = math.radians(20.0)
_LIGHT = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH = math.sqrt(sum(component * component for component in _LIGHT))
LIGHT = tuple(component / _LIGHT_LENGTH for component in _LIGHT)
Vector = tuple[float, float, float]


def world_to_view(x: float, y: float, z: float) -> Vector:
    return (x, y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH))


def dot(first: Vector, second: Vector) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))


def angle_difference(first: float, second: float) -> float:
    return (first - second + 180.0) % 360.0 - 180.0


def pick(ramp: str, brightness: float) -> str:
    return ramp[min(len(ramp) - 1, max(0, int(brightness * len(ramp))))]


def shade(ramp: str, normal_view: Vector, *, shift: int = 0) -> str:
    lambert = max(0.0, dot(normal_view, LIGHT))
    index = min(len(ramp) - 1, max(0, int((0.08 + 0.8 * lambert) * len(ramp)) + shift))
    return ramp[index]


class Pose(BaseModel):
    """Everything a frame may vary. All defaults give the neutral standing owl."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    body_dx: int = 0
    body_dy: int = 0
    breath: float = 0.0  # 0..1, fattens the can slightly
    squash: float = 0.0  # pixels the can is pressed down (negative stretches it)
    lean: float = 0.0  # pixels the top of the can shifts sideways
    head_turn: float = 0.0  # degrees the face turns away from the body yaw
    eye_mode: str = 'open'  # 'open', or anything else leaves the eyes blank for a module to stamp
    eye_lid: float = 0.0  # 0 open .. 1 closed, lid comes down from the top
    eye_lid_slant: float = (
        0.0  # positive covers the inner corners (angry), negative the outer (sad)
    )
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
    shadow_dx: int = 0
    tuft_lift: float = 0.0  # vent tabs: pixels added to their height
    tail_phase: float = 0.0
    tail_lift: float = 0.0
    charge: float = 0.6  # 0..1, how full the chest bar is
    bar_lit: str = 'c'  # lit cell glyph ('c' cyan, 'u' red, 'H' pink)
    bar_top: str = 'C'


# --------------------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------------------
def can_dimensions(pose: Pose) -> tuple[float, float]:
    radius = RADIUS + 0.4 * pose.breath + 0.45 * max(0.0, pose.squash)
    height = HEIGHT - pose.squash + 0.3 * pose.breath
    return radius, height


def head_yaw_of(yaw: float, pose: Pose) -> float:
    """The face turns about 28 degrees toward the viewer so side views still show an eye."""
    return yaw + pose.head_turn - 28.0 * math.sin(math.radians(yaw))


def lean_at(y: float, top: float, height: float, pose: Pose) -> float:
    """Sideways shift of a row: the top leans fully, the base not at all."""
    amount = max(0.0, min(1.0, 1.0 - (y - top) / (height + TILT_Y)))
    return pose.lean * amount


def eye_screen_points(pose: Pose, yaw: float = 0.0) -> list[tuple[float, float, float]]:
    """(x, y, depth) of the centers of the left and right eye on screen."""
    radius, height = can_dimensions(pose)
    top = TOP_Y + pose.body_dy
    head_yaw = math.radians(head_yaw_of(yaw, pose))
    points = []
    for side in (-1, 1):
        azimuth = head_yaw + math.radians(side * EYE_AZIMUTH)
        y = top + EYE_CENTER_HEIGHT + TILT_Y * math.cos(azimuth)
        x = CENTER_X + pose.body_dx + radius * math.sin(azimuth) + lean_at(y, top, height, pose)
        points.append((x, y, math.cos(azimuth)))
    return points


def draw_shadow(canvas: Canvas, *, center_x: float, scale: float = 1.0) -> None:
    if scale <= 0.05:
        return
    for y in range(28, 32):
        for x in range(SIZE):
            u = (x + 0.5 - center_x) / (8.6 * scale)
            v = (y + 0.5 - 30.6) / (1.9 * scale)
            squared = u * u + v * v
            if squared <= 1.0:
                canvas.set(x, y, 'z' if squared < 0.45 else 'x', only_empty=True)


def draw_feet(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, bottom: int) -> None:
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
        canvas.set(base_x, base_y, 'B')
        canvas.set(base_x, base_y + 1, 'B')
        canvas.set(toe_x, toe_y + 1, 'T')
        canvas.set(toe_x, toe_y + 2, 't')
        if abs(facing[0]) < 0.4:
            canvas.set(base_x + 1, base_y + 1, 'B')
            canvas.set(base_x - 1, base_y + 1, 'B')
            canvas.set(base_x, base_y + 2, 't')


def draw_tail(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, top: float, height: float
) -> None:
    """Two bent brass capacitor leads (a long one and a short one) trailing from the base."""
    radians = math.radians(yaw)
    back_x, back_z = -math.sin(radians), -math.cos(radians)
    lateral_x, lateral_z = math.cos(radians), -math.sin(radians)
    front_amount = max(0.0, math.cos(radians))
    away_amount = max(0.0, -math.cos(radians))
    side_amount = abs(math.sin(radians))
    for side, length in ((-1, 7.0), (1, 5.0)):
        start_x = center_x + back_x * 4.2 + lateral_x * side * 2.0
        start_y = top + height + TILT_Y * back_z * 0.6 - 2.5 + 1.0 * away_amount
        previous = None
        steps = int(length * 2)
        for step in range(steps + 1):
            t = step / steps
            wave = 1.2 * math.sin(2.0 * math.pi * (0.9 * t + pose.tail_phase)) * t
            out = length * t
            # leads reach outward along the back and fan sideways; in front views they peek out
            # at the sides of the base so they are not hidden by the can
            screen_x = (
                start_x
                + back_x * out
                + lateral_x * side * (1.0 + 4.5 * (1.0 - side_amount)) * t
                + wave * (0.4 + front_amount)
            )
            screen_y = (
                start_y
                + back_z * out * math.sin(PITCH)
                + lateral_z * side * 1.0 * t
                + (2.4 + 1.2 * front_amount) * t * t
                - pose.tail_lift * t
                + wave * side_amount * 0.9
            )
            cell = (round(screen_x - 0.5), round(screen_y - 0.5))
            if cell != previous:
                canvas.set(*cell, 'T' if t > 0.85 else 'B')
                previous = cell


# --- wings (the lever / 3D wing code follows Hertz) ---
def _spread_wing(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    side: int,
    *,
    center_x: float,
    center_y: float,
    radius: float,
) -> None:
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = tuple(lateral[i] * (radius - 0.6) + up[i] * 2.4 for i in range(3))
    tip_direction = tuple(lateral[i] * math.cos(angle) + up[i] * math.sin(angle) for i in range(3))
    tip = tuple(
        shoulder[i] + tip_direction[i] * span + facing[i] * pose.wing_sweep for i in range(3)
    )

    def point(base: Vector, along: float) -> Vector:
        return tuple(base[i] + facing[i] * along for i in range(3))

    leading_root, trailing_root = point(shoulder, 1.2), point(shoulder, -chord)
    leading_tip, trailing_tip = point(tip, 0.4), point(tip, -chord * 0.55)
    span_steps = max(10, int(span * 3.5))
    chord_steps = max(8, int(chord * 3.5))
    feathers = 4
    for span_index in range(span_steps + 1):
        u = span_index / span_steps
        edge = 0.62 + 0.38 * ((u * feathers) % 1.0) if u < 0.96 else 0.5
        for chord_index in range(chord_steps + 1):
            v = chord_index / chord_steps
            if v > edge:
                continue
            lead = tuple(leading_root[i] + (leading_tip[i] - leading_root[i]) * u for i in range(3))
            trail = tuple(
                trailing_root[i] + (trailing_tip[i] - trailing_root[i]) * u for i in range(3)
            )
            world = tuple(lead[i] + (trail[i] - lead[i]) * v for i in range(3))
            view_x, view_y, _ = world_to_view(*world)
            view_y -= v * chord * 0.62
            pixel_x, pixel_y = round(center_x + view_x - 0.5), round(center_y - view_y - 0.5)
            glyph = 'N' if v < 0.12 else 'n' if v < 0.45 else 'K' if v < 0.78 else 'k'
            if v > edge - 0.12 and v > 0.5:
                glyph = 'C'
            canvas.set(pixel_x, pixel_y, glyph)


def _side_wing(
    canvas: Canvas, yaw: float, pose: Pose, side: int, *, center_x: float, center_y: float
) -> None:
    """A wing seen from the side: it pivots at the shoulder in the screen plane, like a lever."""
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0
    near = -sine * side > 0.0 or abs(sine) < 0.3
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    span = pose.wing_span * 1.15 * (1.0 if near else 0.82)
    chord = pose.wing_chord * (1.0 if near else 0.85)
    bias_x, bias_y = back * (math.cos(angle) + 0.4), -math.sin(angle)
    length = math.hypot(bias_x, bias_y)
    axis = (bias_x / length, bias_y / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    root = (
        center_x + back * 2.4 + (0.0 if near else back * 0.5),
        center_y - 2.4 - (0.0 if near else 1.5),
    )
    steps_along = max(12, int(span * 4))
    steps_across = max(8, int(chord * 4))
    feathers = 4
    for along_index in range(steps_along + 1):
        u = along_index / steps_along
        edge = 0.6 + 0.4 * ((u * feathers) % 1.0) if u < 0.95 else 0.45
        width = chord * (1.0 - 0.4 * u)
        for across_index in range(steps_across + 1):
            v = across_index / steps_across
            if v > edge:
                continue
            x = root[0] + axis[0] * span * u + perpendicular[0] * width * (v - 0.25)
            y = root[1] + axis[1] * span * u + perpendicular[1] * width * (v - 0.25)
            level = 3 if v < 0.14 else 2 if v < 0.45 else 1 if v < 0.78 else 0
            if not near:
                level = max(0, level - 1)
            glyph = WING[level]
            if v > edge - 0.12 and v > 0.5:
                glyph = 'C' if near else 'n'
            canvas.set(round(x - 0.5), round(y - 0.5), glyph)


def _wing(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    side: int,
    *,
    center_x: float,
    center_y: float,
    radius: float,
) -> None:
    if abs(math.sin(math.radians(yaw))) > 0.5:
        _side_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y)
    else:
        _spread_wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y, radius=radius)


def draw_wings(
    canvas: Canvas,
    yaw: float,
    pose: Pose,
    *,
    center_x: float,
    center_y: float,
    radius: float,
    front: bool,
) -> None:
    if pose.wings != 'spread':
        return
    for side in (-1, 1):
        depth = -math.sin(math.radians(yaw)) * side
        if (depth > 0.3) == front:
            _wing(canvas, yaw, pose, side, center_x=center_x, center_y=center_y, radius=radius)


# --- the can ---
def draw_can(canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, top: float) -> None:
    radius, height = can_dimensions(pose)
    head_yaw = head_yaw_of(yaw, pose)
    pixels_per_degree = radius * math.pi / 180.0
    for y in range(math.floor(top - TILT_Y) - 1, math.ceil(top + height + TILT_Y) + 2):
        shift = lean_at(y, top, height, pose)
        for x in range(math.floor(center_x - radius) - 3, math.ceil(center_x + radius) + 4):
            u = (x + 0.5 - center_x - shift) / radius
            if abs(u) > 1.0:
                continue
            azimuth = math.asin(u)
            cosine = math.cos(azimuth)
            front_rim = top + TILT_Y * cosine
            v = (top - (y + 0.5)) / TILT_Y
            if y + 0.5 < front_rim:
                if u * u + v * v <= 1.0:
                    canvas.set(x, y, top_glyph(u, v))
                continue
            h = y + 0.5 - front_rim
            if h > height:
                continue
            azimuth_degrees = math.degrees(azimuth)
            normal = world_to_view(math.sin(azimuth), 0.0, cosine)
            canvas.set(
                x,
                y,
                side_glyph(
                    azimuth_degrees, h, normal, yaw, head_yaw, pose, pixels_per_degree, height
                ),
            )
    draw_vent(canvas, yaw, pose, center_x=center_x + pose.lean * 0.9, top=top, radius=radius)
    draw_beak(canvas, head_yaw, pose, center_x=center_x, top=top, radius=radius, height=height)


def top_glyph(u: float, v: float) -> str:
    """Brushed-aluminum top: concentric banding, lit from the upper left, a bright rim lip."""
    distance = math.hypot(u, v)
    brightness = 0.55 - 0.22 * u + 0.12 * v
    if distance > 0.78:
        brightness += 0.2 if (u < 0.35 or v > 0.0) else -0.05
    elif int(distance * 5) % 2 == 0:
        brightness += 0.07
    return pick(ALUMINUM, brightness)


def draw_vent(
    canvas: Canvas, yaw: float, pose: Pose, *, center_x: float, top: float, radius: float
) -> None:
    """The scored cross vent on top, plus four tabs on the rim that pop up with tuft_lift."""
    radians = math.radians(yaw)
    for arm in range(4):
        angle = radians + arm * math.pi / 2.0
        unit_x, unit_z = math.sin(angle), math.cos(angle)
        tip_x = center_x + unit_x * radius * 0.62
        tip_y = top + unit_z * TILT_Y * 0.62
        canvas.line(
            round(center_x - 0.5), round(top - 0.5), round(tip_x - 0.5), round(tip_y - 0.5), '2'
        )
    # tabs: a small raised petal at each of the four rim points, taller on the sides
    for arm in range(4):
        angle = radians + arm * math.pi / 2.0
        unit_x, unit_z = math.sin(angle), math.cos(angle)
        base_x = center_x + unit_x * radius * 0.9
        base_y = top + unit_z * TILT_Y * 0.9
        lift = max(0.0, 2.0 + pose.tuft_lift) * (0.7 + 0.3 * abs(unit_x))
        if unit_z > 0.0 and pose.tuft_lift <= 0.0:
            continue  # resting near tabs lie flat on the top face
        count = max(1, round(lift + 0.4))
        count = max(1, min(count, round(base_y - 0.5)))  # never clipped by the top edge
        cell_x = round(base_x - 0.5)
        cell_y = round(base_y - 0.5)
        for step in range(count):
            canvas.set(cell_x, cell_y - step, 'W' if step == count - 1 else 'w')
            if unit_x * (1 if unit_x > 0 else -1) > 0.5 and step < count - 1:
                canvas.set(cell_x + (1 if unit_x > 0 else -1), cell_y - step, 'Z')


def draw_beak(
    canvas: Canvas,
    head_yaw: float,
    pose: Pose,
    *,
    center_x: float,
    top: float,
    radius: float,
    height: float,
) -> None:
    azimuth = math.radians(head_yaw)
    depth = math.cos(azimuth)
    if depth < 0.15:
        return
    beak_height = 7.3
    y = top + beak_height + TILT_Y * depth
    x = center_x + pose.body_dx * 0 + radius * math.sin(azimuth) + lean_at(y, top, height, pose)
    cell_x, cell_y = math.floor(x), math.floor(y)
    if depth > 0.7:
        canvas.bitmap(['TB', 'Bt', '.t'], cell_x - 1, cell_y - 1)
        for gap in range(pose.beak_open):
            canvas.bitmap(['oo'], cell_x - 1, cell_y + 2 + gap)
            canvas.bitmap(['Bt'], cell_x - 1, cell_y + 3 + gap)
    else:
        outward = 1 if x >= center_x else -1
        canvas.set(cell_x, cell_y - 1, 'T')
        canvas.set(cell_x + outward, cell_y - 1, 'B')
        canvas.set(cell_x, cell_y, 'B')
        canvas.set(cell_x + outward, cell_y, 't')
        if depth < 0.45:
            canvas.set(cell_x + 2 * outward, cell_y, 't')
        for gap in range(pose.beak_open):
            canvas.set(cell_x, cell_y + 1 + gap, 'o')
            canvas.set(cell_x + outward, cell_y + 2 + gap, 'B')


def eye_glyph(
    azimuth_degrees: float,
    h: float,
    normal: Vector,
    head_yaw: float,
    pose: Pose,
    pixels_per_degree: float,
) -> str | None:
    """A glyph if the pixel is inside an eye, else None."""
    for side in (-1, 1):
        offset = (
            angle_difference(azimuth_degrees, head_yaw + side * EYE_AZIMUTH) * pixels_per_degree
        )
        rx, ry = EYE_RADIUS_X * pose.eye_scale, EYE_RADIUS_Y * pose.eye_scale
        ex, ey = offset / rx, (h - EYE_CENTER_HEIGHT) / ry
        distance = math.hypot(ex, ey)
        if distance > 1.0:
            continue
        if pose.eye_mode != 'open':
            return pick(DISC, 0.7)
        top_fraction = (ey + 1.0) / 2.0
        inner = side * ex * -1.0  # positive toward the nose
        if top_fraction < pose.eye_lid + pose.eye_lid_slant * inner:
            return (
                'o'
                if top_fraction > pose.eye_lid + pose.eye_lid_slant * inner - 0.28
                else pick(DISC, 0.45)
            )
        if distance > 0.8:
            return 'o'
        pupil_x = (offset - pose.look_x) / (1.05 * pose.pupil)
        pupil_y = (h - EYE_CENTER_HEIGHT - pose.look_y) / (1.15 * pose.pupil)
        if math.hypot(pupil_x, pupil_y) <= 1.0:
            return 'o'
        if ex < -0.3 and ey < -0.3:
            return 'W' if ex + ey < -0.85 else 'I'
        return 'j' if ex + ey > 0.5 else 'i'
    return None


def side_glyph(
    azimuth_degrees: float,
    h: float,
    normal: Vector,
    yaw: float,
    head_yaw: float,
    pose: Pose,
    pixels_per_degree: float,
    height: float,
) -> str:
    """The sleeve texture at (azimuth, height): everything that is printed on or stuck to the can."""
    # bottom rim band (crimped aluminum)
    if h >= height - (height - RIM_START):
        return pick(
            ALUMINUM,
            0.35 + 0.5 * max(0.0, dot(normal, LIGHT)) + (0.15 if h < RIM_START + 0.6 else 0.0),
        )
    # face: facial disc and eyes, in the head
    if h < GROOVE[0]:
        eye = eye_glyph(azimuth_degrees, h, normal, head_yaw, pose, pixels_per_degree)
        if eye is not None:
            return eye
        face_x = angle_difference(azimuth_degrees, head_yaw) * pixels_per_degree / DISC_HALF_WIDTH
        face_y = (h - DISC_CENTER_HEIGHT) / DISC_HALF_HEIGHT
        face_distance = abs(face_x) ** 2.6 + abs(face_y) ** 2.6
        if face_distance <= 1.0:
            return shade(DISC, normal, shift=-1 if face_distance > 0.72 else 0)
    # groove ring between head and belly
    if GROOVE[0] <= h < GROOVE[1]:
        return '1' if h < GROOVE[0] + 0.6 else shade(SLEEVE, normal, shift=-1)
    if GROOVE[1] <= h < GROOVE[1] + 0.8:
        return shade(SLEEVE, normal, shift=1)
    # the stripe of minus marks down the back (head and belly)
    back_offset = angle_difference(azimuth_degrees, yaw + 180.0) * pixels_per_degree
    if abs(back_offset) <= 2.3 and h < RIM_START:
        if abs(back_offset) <= 1.3 and int(h) % 3 == 1 and h > 0.5:
            return shade(SLEEVE, normal, shift=-1)
        lit = shade(STRIPE, normal)
        return lit
    # folded wings drape over the back and sides
    if pose.wings == 'folded' and h >= GROOVE[0] + 0.2:
        t = (h - GROOVE[0]) / (RIM_START - GROOVE[0] + 0.5)
        for side in (-1, 1):
            relative = abs(angle_difference(azimuth_degrees, yaw + side * 100.0))
            half_width = 38.0 * (1.0 - 0.7 * t**1.5)
            if relative <= half_width and t <= 1.0:
                level = shade(WING, normal, shift=-1 if int(h * 1.3) % 2 == 0 else 0)
                if relative > half_width - 5.0:
                    level = shade(WING, normal, shift=-1)
                return level
    # chest bar: a vertical glow bar in a dark frame
    bar_offset = angle_difference(azimuth_degrees, yaw) * pixels_per_degree
    if abs(bar_offset) <= 1.95 and GROOVE[1] + 0.2 <= h < RIM_START:
        if abs(bar_offset) <= 1.05 and BAR_TOP <= h < BAR_TOP + BAR_CELLS:
            from_bottom = BAR_CELLS - 1 - int(h - BAR_TOP)
            full_cells = int(pose.charge * BAR_CELLS + 0.01)
            if from_bottom < full_cells:
                return pose.bar_top if from_bottom == full_cells - 1 else pose.bar_lit
            if from_bottom == full_cells and pose.charge * BAR_CELLS - full_cells > 0.2:
                return 'd'
            return 'D'
        return 'y'
    return shade(SLEEVE, normal)


def draw_owl(direction: str, pose: Pose | None = None, *, finalize: bool = True) -> Canvas:
    """Draw the whole owl facing `direction`. With finalize=False the outline and shadow are skipped."""
    pose = pose or Pose()
    yaw = YAW[direction]
    canvas = Canvas()
    radius, height = can_dimensions(pose)
    center_x = CENTER_X + pose.body_dx
    top = TOP_Y + pose.body_dy
    mid_y = top + height * 0.5
    facing_away = math.cos(math.radians(yaw)) < -0.2
    draw_wings(canvas, yaw, pose, center_x=center_x, center_y=mid_y, radius=radius, front=False)
    if not facing_away:
        draw_tail(canvas, yaw, pose, center_x=center_x, top=top, height=height)
    if pose.feet:
        draw_feet(canvas, yaw, pose, center_x=center_x, bottom=round(top + height + TILT_Y) - 2)
    draw_can(canvas, yaw, pose, center_x=center_x, top=top)
    if facing_away:
        draw_tail(canvas, yaw, pose, center_x=center_x, top=top, height=height)
    draw_wings(canvas, yaw, pose, center_x=center_x, center_y=mid_y, radius=radius, front=True)
    if finalize:
        finalize_canvas(canvas, pose)
    return canvas


def finalize_canvas(canvas: Canvas, pose: Pose | None = None) -> None:
    """Outline and ground shadow. Call once, after any props have been drawn."""
    pose = pose or Pose()
    canvas.outline()
    draw_shadow(canvas, center_x=16.0 + pose.shadow_dx, scale=pose.shadow)


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    return draw_owl(direction, pose).rows()
