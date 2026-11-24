"""Tempest: palette, a tiny ellipsoid ray-caster, and the owl model.

Tempest is a storm in a bottle: a fat thundercloud of an owl. The body is built from overlapping
fluffy ellipsoids (cloud lumps) so every one of the eight views comes from the same 3D model, with
the light fixed at the upper left of the screen. Nothing is mirrored, so the west views are true
views and nothing can read backwards.

Coordinates in the model: x is the owl's left (the viewer's right when it faces the viewer), y is
up, z is the direction the owl faces. Directions rotate the owl: s faces the viewer, e faces
screen right, n faces away.
"""

import math

import numpy as np
from pydantic import BaseModel, ConfigDict

SIZE = 32
KEY = '@'
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
YAW = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}

# --- palette -------------------------------------------------------------------------------
# Body slate ramp 1-7 (dark to white), wing ramp a-e, eye ramp y Y j h, cyan c C D, beak q Q,
# outline o, soft shadow z. Module glyphs are reserved per emote module below.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    KEY: (255, 0, 255, 255),
    'o': (14, 18, 30, 255),
    '1': (66, 76, 98, 255),
    '2': (88, 99, 122, 255),
    '3': (114, 126, 148, 255),
    '4': (142, 154, 173, 255),
    '5': (172, 183, 199, 255),
    '6': (208, 216, 226, 255),
    '7': (244, 247, 251, 255),
    'a': (34, 40, 62, 255),
    'b': (48, 57, 84, 255),
    'd': (64, 76, 108, 255),
    'e': (86, 101, 136, 255),
    'f': (118, 136, 172, 255),
    'h': (214, 150, 40, 255),
    'y': (255, 214, 72, 255),
    'Y': (255, 238, 140, 255),
    'j': (255, 252, 222, 255),
    'c': (79, 227, 255, 255),
    'C': (176, 245, 255, 255),
    'D': (28, 146, 190, 255),
    'q': (232, 140, 32, 255),
    'Q': (255, 188, 70, 255),
    'r': (200, 112, 28, 255),
    'z': (0, 0, 0, 72),
}
# Glyphs each emote module may add (the build refuses anything else).
MODULE_GLYPHS = {
    'locomotion': '',
    'emotes_a': 'gGkKlL',
    'emotes_b': 'nNsS',
}

BODY_RAMP = '1234567'
WING_RAMP = 'abdef'
EYE_RAMP = 'hyYj'
BEAK_RAMP = 'rqQ'


# --- ray-caster ----------------------------------------------------------------------------
class Material(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    ramp: str
    bias: float = 0.0
    dither: float = 0.0


MATERIALS = {
    'cloud': Material(ramp=BODY_RAMP, bias=-0.04, dither=0.5),
    'light': Material(ramp=BODY_RAMP, bias=0.1, dither=0.5),
    'dark': Material(ramp=BODY_RAMP, bias=-0.3, dither=0.4),
    'wing': Material(ramp=WING_RAMP, bias=0.25, dither=0.3),
    'wingedge': Material(ramp=BODY_RAMP, bias=0.1, dither=0.3),
    'eye': Material(ramp=EYE_RAMP, bias=0.15),
    'beak': Material(ramp=BEAK_RAMP, bias=0.0),
    'foot': Material(ramp='rq', bias=0.0),
    'pupil': Material(ramp='o'),
    'lid': Material(ramp='a'),
    'bolt_cyan': Material(ramp='c'),
    'bolt_white': Material(ramp='C'),
    'bolt_yellow': Material(ramp='Y'),
}

BAYER = np.array([[0.0, 0.5], [0.75, 0.25]]) - 0.375

PITCH = math.radians(20.0)
LIGHT = np.array([-0.5, 0.62, 0.6])
LIGHT = LIGHT / np.linalg.norm(LIGHT)
MODEL_SCALE = 0.9


class Primitive(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, extra='forbid')
    center: tuple[float, float, float]
    radii: tuple[float, float, float]
    material: str = 'cloud'
    rotation: object = None  # 3x3 matrix, local axes as columns, in body space


def rotation_z(degrees: float) -> np.ndarray:
    angle = math.radians(degrees)
    cosine, sine = math.cos(angle), math.sin(angle)
    return np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])


def frame_from_axes(long_axis: np.ndarray, hint: np.ndarray) -> np.ndarray:
    """Orthonormal columns: long axis, thin axis, chord axis (hint made perpendicular)."""
    long_axis = long_axis / np.linalg.norm(long_axis)
    chord = hint - np.dot(hint, long_axis) * long_axis
    if np.linalg.norm(chord) < 1e-6:
        chord = np.array([1.0, 0.0, 0.0]) - long_axis[0] * long_axis
    chord = chord / np.linalg.norm(chord)
    thin = np.cross(long_axis, chord)
    return np.column_stack([long_axis, thin, chord])


def segment(start: tuple, end: tuple, thickness: float, material: str) -> Primitive:
    start_vector, end_vector = np.array(start, float), np.array(end, float)
    axis = end_vector - start_vector
    length = float(np.linalg.norm(axis))
    frame = frame_from_axes(
        axis, np.array([0.0, 0.0, 1.0]) if abs(axis[2]) < 0.9 * length else np.array([1.0, 0, 0])
    )
    center = (start_vector + end_vector) / 2
    return Primitive(
        center=tuple(center), radii=(length / 2 + thickness * 0.6, thickness, thickness * 0.8),
        material=material, rotation=frame,
    )  # fmt: skip


def view_matrix(yaw_degrees: float) -> np.ndarray:
    yaw = math.radians(yaw_degrees)
    cosine, sine = math.cos(yaw), math.sin(yaw)
    yaw_matrix = np.array([[cosine, 0.0, sine], [0.0, 1.0, 0.0], [-sine, 0.0, cosine]])
    pitch_matrix = np.array([
        [1.0, 0.0, 0.0],
        [0.0, math.cos(PITCH), -math.sin(PITCH)],
        [0.0, math.sin(PITCH), math.cos(PITCH)],
    ])
    return pitch_matrix @ yaw_matrix


def cast(
    primitives: list[Primitive],
    yaw_degrees: float,
    origin_x: float,
    origin_y: float,
    scale: float = MODEL_SCALE,
    shade: float = 0.0,
) -> list[list[str]]:
    """Ray-cast ellipsoids orthographically; returns a 32x32 glyph grid ('@' where empty)."""
    view = view_matrix(yaw_degrees)
    xs = np.arange(SIZE) + 0.5 - origin_x
    ys = origin_y - (np.arange(SIZE) + 0.5)
    pixel_x, pixel_y = np.meshgrid(xs, ys)
    depth = np.full((SIZE, SIZE), -1e9)
    grid = [[KEY] * SIZE for _ in range(SIZE)]
    for primitive in primitives:
        local_to_body = np.eye(3) if primitive.rotation is None else primitive.rotation
        local_to_view = view @ local_to_body
        center_view = view @ (np.array(primitive.center) * scale)
        radii = np.array(primitive.radii) * scale
        to_local = local_to_view.T
        offset_x, offset_y = pixel_x - center_view[0], pixel_y - center_view[1]
        a_vectors = (
            np.stack([offset_x, offset_y, np.zeros_like(offset_x)], axis=-1) @ to_local.T / radii
        )
        b_vector = to_local @ np.array([0.0, 0.0, 1.0]) / radii
        b_squared = float(b_vector @ b_vector)
        dot_ab = a_vectors @ b_vector
        discriminant = dot_ab**2 - (np.sum(a_vectors**2, axis=-1) - 1.0) * b_squared
        hit = discriminant > 0
        t_values = (-dot_ab + np.sqrt(np.where(hit, discriminant, 0.0))) / b_squared
        hit_depth = center_view[2] + t_values * 1.0
        # depth along view z: t is measured from the center plane, so depth = center z + t
        closer = hit & (hit_depth > depth)
        if not closer.any():
            continue
        material = MATERIALS[primitive.material]
        local_points = (a_vectors + t_values[..., None] * b_vector) * radii
        normals_local = local_points / radii**2
        normals_view = normals_local @ local_to_view.T
        normals_view /= np.linalg.norm(normals_view, axis=-1, keepdims=True) + 1e-9
        for row, column in zip(*np.nonzero(closer), strict=True):
            depth[row, column] = hit_depth[row, column]
            lambert = max(0.0, float(normals_view[row, column] @ LIGHT))
            brightness = 0.14 + 0.72 * lambert + material.bias + shade
            count = len(material.ramp)
            if count == 1:
                grid[row][column] = material.ramp
                continue
            threshold = BAYER[row % 2][column % 2] * material.dither
            index = int(brightness * (count - 1) + 0.5 + threshold)
            grid[row][column] = material.ramp[max(0, min(count - 1, index))]
    return grid


# --- pose ----------------------------------------------------------------------------------
class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    body_dx: float = 0.0
    body_dy: float = 0.0
    head_dy: float = 0.0
    head_roll: float = 0.0  # degrees about the facing axis (tilt)
    head_dx: float = 0.0
    puff: float = 0.0  # extra fluff 0..1 (breathing)
    lid_left: float = 0.0  # 0 open .. 1 shut
    lid_right: float = 0.0
    eye_scale: float = 1.0
    look_x: float = 0.0
    look_y: float = 0.0
    brow_left: float = 0.0  # degrees, positive = scowl (inner end low)
    brow_right: float = 0.0
    brow_lift: float = 0.0
    beak_open: float = 0.0
    wing_mode: str = 'fold'  # fold or spread
    wing_angle_left: float = -82.0  # degrees, positive up
    wing_angle_right: float = -82.0
    wing_length: float = 8.0
    wing_chord: float = 4.6
    wing_shoulder: float = 9.0
    wing_sweep: float = 0.0  # extra backward sweep in degrees
    foot_left: float = 0.0  # forward step in z
    foot_right: float = 0.0
    foot_lift_left: float = 0.0
    foot_lift_right: float = 0.0
    feet: bool = True
    tail_swing: float = 0.0
    tail_lift: float = 0.0
    crest_sway: float = 0.0
    crest_lift: float = 0.0
    body_scale: float = 1.0
    model_scale: float = MODEL_SCALE
    shade: float = 0.0  # global brightness shift: negative gloom, positive flash
    shadow: float = 1.0  # 0 none
    shadow_dx: float = 0.0
    bolt_phase: int = 0
    bolt_count: int = 2
    chest_glow: bool = True


def lump(
    x: float, y: float, z: float, radius: float, material: str = 'cloud', squash: float = 1.0
) -> Primitive:
    return Primitive(center=(x, y, z), radii=(radius, radius * squash, radius), material=material)


def surface_z(x: float, y: float, *, front: bool) -> float:
    """Body front/back surface z for the main body ellipsoid, for decals."""
    value = 1.0 - (x / 8.4) ** 2 - (y / 7.4) ** 2
    z = 7.0 * math.sqrt(max(value, 0.05))
    return z if front else -z


def body_primitives(pose: Pose) -> list[Primitive]:
    puff = pose.puff
    scale = pose.body_scale
    primitives = [
        Primitive(
            center=(0, 0, 0),
            radii=(8.4 * scale + 0.4 * puff, 7.4 * scale + 0.3 * puff, 7.0 * scale + 0.3 * puff),
        ),
        lump(-6.4 * scale, -3.2, 1.0, 4.4 + 0.3 * puff),
        lump(6.4 * scale, -3.2, 1.0, 4.4 + 0.3 * puff),
        lump(-4.0, -5.0, -2.0, 3.4),
        lump(4.0, -5.0, -2.0, 3.4),
        lump(0, -5.2, 2.0, 4.6, 'cloud', 0.7),
        Primitive(center=(0, -2.8, 3.6), radii=(5.0, 4.8, 3.6), material='light'),
    ]
    return primitives


def head_primitives(pose: Pose) -> list[Primitive]:
    """Head parts in head-local coordinates (origin at the head center)."""
    crest = pose.crest_lift
    sway = pose.crest_sway
    parts = [
        Primitive(center=(0, 0, 0), radii=(8.6, 5.7, 6.4)),
        lump(-4.4 + sway * 0.4, 4.6 + crest, -0.5, 3.6, 'light'),
        lump(4.4 + sway * 0.4, 4.6 + crest, -0.5, 3.6, 'light'),
        lump(0.0 + sway, 5.9 + crest, -1.6, 3.5, 'light'),
        lump(-6.4, -2.4, 0.8, 3.1),
        lump(6.4, -2.4, 0.8, 3.1),
        Primitive(center=(0, -0.4, 4.0), radii=(6.8, 4.7, 2.8), material='light'),
    ]
    eye_height = 2.9 * pose.eye_scale
    eye_width = 2.7 * pose.eye_scale
    for side, lid, brow in (
        (-1, pose.lid_left, pose.brow_left),
        (1, pose.lid_right, pose.brow_right),
    ):
        # the screen-left eye sits at -x; brow tilt is mirrored so a scowl points down at the beak
        center_x = side * 3.5
        open_height = max(0.35, eye_height * (1.0 - 0.9 * lid))
        eye_y = -0.3 - (eye_height - open_height) * 0.2
        if lid > 0.85:
            parts.append(
                Primitive(center=(center_x, -0.9, 5.4), radii=(2.6, 0.55, 2.0), material='lid')
            )
        else:
            parts.append(
                Primitive(
                    center=(center_x, eye_y, 5.2),
                    radii=(eye_width, open_height, 2.0),
                    material='eye',
                )
            )
            pupil_x = center_x + pose.look_x * 0.9
            pupil_y = eye_y + pose.look_y * 0.9
            parts.append(
                Primitive(
                    center=(pupil_x, pupil_y, 6.5),
                    radii=(1.1 * pose.eye_scale, min(1.4, open_height * 0.62), 1.0),
                    material='pupil',
                )
            )
        brow_angle = -side * brow  # left brow (x<0) rises toward -x when scowling
        brow_center_y = 3.0 + pose.brow_lift + (0.9 if lid > 0.4 else 0.0) * 0.0 - lid * 1.2
        parts.append(
            Primitive(
                center=(center_x, brow_center_y, 5.1),
                radii=(3.5, 0.9, 1.8),
                material='dark',
                rotation=rotation_z(brow_angle),
            )
        )
    parts.append(Primitive(center=(0, -2.5, 7.3), radii=(1.25, 1.4, 1.5), material='beak'))
    if pose.beak_open > 0:
        parts.append(
            Primitive(
                center=(0, -3.4 - pose.beak_open, 7.0), radii=(1.0, 0.8, 1.2), material='beak'
            )
        )
    return parts


def wing_primitives(pose: Pose, yaw_degrees: float) -> list[Primitive]:
    result: list[Primitive] = []
    sine_yaw = abs(math.sin(math.radians(yaw_degrees)))
    sweep_degrees = (
        (18.0 + 62.0 * sine_yaw + pose.wing_sweep) if pose.wing_mode == 'spread' else 8.0
    )
    for side, angle in ((-1, pose.wing_angle_left), (1, pose.wing_angle_right)):
        angle_radians, sweep = math.radians(angle), math.radians(sweep_degrees)
        direction = np.array(
            [side * math.cos(angle_radians) * math.cos(sweep), math.sin(angle_radians),
             -math.cos(angle_radians) * math.sin(sweep)]
        )  # fmt: skip
        shoulder = np.array([side * pose.wing_shoulder, 1.4, -0.4])
        length = pose.wing_length * (1.0 + 0.4 * sine_yaw if pose.wing_mode == 'spread' else 1.0)
        if pose.wing_mode == 'spread':
            # a billboard wing: its broad face turns toward the camera in every direction, so the
            # stroke keeps its width from the front, the side and from behind
            camera_in_body = view_matrix(yaw_degrees).T @ np.array([0.0, 0.0, 1.0])
            thin = camera_in_body - np.dot(camera_in_body, direction) * direction
            thin = thin / np.linalg.norm(thin)
            frame = np.column_stack([direction, thin, np.cross(direction, thin)])
        else:
            frame = frame_from_axes(direction, np.array([0.0, 0.0, 1.0]))
        center = shoulder + direction * (length / 2)
        result.append(
            Primitive(
                center=tuple(center),
                radii=(length / 2 + 0.6, 1.7, pose.wing_chord),
                material='wing',
                rotation=frame,
            )
        )
        if pose.wing_mode == 'spread':
            chord_up = frame[:, 2] * (
                1.0 if (view_matrix(yaw_degrees) @ frame[:, 2])[1] >= 0 else -1.0
            )
            for chord_offset, streak_material, streak_length in (
                (0.62, 'wingedge', 0.5),
                (-0.1, 'dark', 0.4),
                (-0.55, 'dark', 0.34),
            ):
                result.append(
                    Primitive(
                        center=tuple(shoulder + direction * length * (0.5 + 0.08 * (1 - streak_length)) + chord_up * chord_offset * pose.wing_chord + frame[:, 1] * 1.2),
                        radii=(length * streak_length, 0.9, 0.9), material=streak_material, rotation=frame,
                    )
                )  # fmt: skip
        # a lighter leading edge and three ragged primary tips
        result.append(
            Primitive(
                center=tuple(shoulder + direction * (length * 0.45) + np.array([0, 0.3, 1.8])),
                radii=(length / 2 - 0.4, 0.9, 1.2), material='wingedge', rotation=frame,
            )
        )  # fmt: skip
        chord_axis = frame[:, 2]
        for offset in (-1.0, 0.0, 1.0):
            tip = (
                shoulder + direction * (length - 0.4) + chord_axis * offset * pose.wing_chord * 0.55
            )
            result.append(
                Primitive(
                    center=tuple(tip + direction * 0.4),
                    radii=(2.2, 1.0, 1.1), material='wingedge', rotation=frame,
                )
            )  # fmt: skip
    return result


def foot_primitives(pose: Pose) -> list[Primitive]:
    if not pose.feet:
        return []
    result = []
    for side, step, lift in (
        (-1, pose.foot_left, pose.foot_lift_left),
        (1, pose.foot_right, pose.foot_lift_right),
    ):
        result.append(
            Primitive(
                center=(side * 3.2, -8.1 + lift, 3.2 + step), radii=(1.9, 0.9, 2.6), material='foot'
            )
        )
    return result


def tail_primitives(pose: Pose) -> list[Primitive]:
    """A zigzag lightning bolt hangs behind and below the cloud: the tail."""
    swing, lift = pose.tail_swing, pose.tail_lift
    points = [
        (0.0, -3.0 + lift, -6.4),
        (2.4 + swing, -5.4 + lift, -7.8),
        (-0.8 + swing, -6.2 + lift, -8.8),
        (2.0 + swing * 1.5, -9.0 + lift * 0.5, -9.6),
    ]
    result = []
    for index in range(len(points) - 1):
        material = 'bolt_white' if index % 2 == 0 else 'bolt_cyan'
        result.append(segment(points[index], points[index + 1], 1.5 - 0.2 * index, material))
    return result


def decal_primitives() -> list[Primitive]:
    """Lucid cyan bolt on the chest and a bigger one down the back."""
    result = []
    chest = [(1.2, -0.2), (-0.6, -2.4), (1.0, -2.8), (-1.0, -5.4)]
    for index in range(len(chest) - 1):
        (x0, y0), (x1, y1) = chest[index], chest[index + 1]
        result.append(
            segment(
                (x0, y0, surface_z(x0, y0, front=True) + 0.5),
                (x1, y1, surface_z(x1, y1, front=True) + 0.5),
                0.7,
                'bolt_cyan',
            )
        )
    back = [(0.8, 3.6), (-2.2, 0.8), (1.8, -0.4), (-1.6, -3.4), (1.2, -5.2)]
    for index in range(len(back) - 1):
        (x0, y0), (x1, y1) = back[index], back[index + 1]
        material = 'bolt_white' if index % 2 else 'bolt_cyan'
        result.append(
            segment((x0, y0, surface_z(x0, y0, front=False) - 0.5), (x1, y1, surface_z(x1, y1, front=False) - 0.5), 0.9, material)
        )  # fmt: skip
    return result


def transform_head(parts: list[Primitive], pose: Pose) -> list[Primitive]:
    pivot = np.array([0.0, 2.5, 0.0])
    head_origin = np.array([0.0 + pose.head_dx, 6.6 + pose.head_dy + 0.4 * pose.puff, 1.2])
    roll = rotation_z(pose.head_roll)
    out = []
    for part in parts:
        local = np.array(part.center)
        center = head_origin + pivot + roll @ (local - pivot)
        rotation = roll if part.rotation is None else roll @ part.rotation
        out.append(
            Primitive(
                center=tuple(center), radii=part.radii, material=part.material, rotation=rotation
            )
        )
    return out


def model(pose: Pose, yaw_degrees: float) -> list[Primitive]:
    parts = []
    parts += tail_primitives(pose)
    parts += foot_primitives(pose)
    parts += body_primitives(pose)
    parts += decal_primitives()
    parts += wing_primitives(pose, yaw_degrees)
    parts += transform_head(head_primitives(pose), pose)
    return parts


# --- 2D finishing --------------------------------------------------------------------------
class Canvas:
    def __init__(self, grid: list[list[str]]) -> None:
        self.grid = grid

    def get(self, x: int, y: int) -> str:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            return self.grid[y][x]
        return KEY

    def put(self, x: int, y: int, glyph: str, *, margin: int = 1, only_empty: bool = False) -> None:
        if margin <= x < SIZE - margin and margin <= y < SIZE - margin:
            if only_empty and self.grid[y][x] != KEY:
                return
            self.grid[y][x] = glyph

    def outline(self) -> None:
        marked = []
        for y in range(SIZE):
            for x in range(SIZE):
                if self.grid[y][x] == KEY and any(
                    self.get(x + dx, y + dy) not in (KEY, 'o', 'z')
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                ):
                    marked.append((x, y))
        for x, y in marked:
            self.grid[y][x] = 'o'

    def shadow(self, center_x: float, row: int, half_width: float) -> None:
        for y_offset, factor in ((0, 1.0), (1, 0.7)):
            half = int(round(half_width * factor))
            for x in range(int(center_x) - half, int(center_x) + half + 1):
                self.put(x, row + y_offset, 'z', only_empty=True, margin=0)

    def rows(self) -> list[str]:
        return [''.join(row) for row in self.grid]


BODY_GLYPHS = set(BODY_RAMP) | set(WING_RAMP)

# Bolt crackle: the starting rows (relative to the body origin) for each phase of the flicker.
CRACKLE_ROWS = ((-9, 0), (-5, 3), (-1, 5), (-7, -2), (2, 6), (-3, 4))
CRACKLE_COLORS = 'CcC'


def crackle(canvas: Canvas, origin_x: float, origin_y: float, pose: Pose) -> None:
    """Lightning arcs jump from the silhouette edge outward, different rows each frame."""
    if pose.bolt_count <= 0:
        return
    for slot in range(pose.bolt_count):
        row_offset_pair = CRACKLE_ROWS[(pose.bolt_phase + slot * 2) % len(CRACKLE_ROWS)]
        row = int(origin_y + row_offset_pair[0])
        side = -1 if (pose.bolt_phase + slot) % 2 == 0 else 1
        columns = range(SIZE) if side == 1 else range(SIZE - 1, -1, -1)
        edge = None
        for column in columns:
            if canvas.grid[row][column] in BODY_GLYPHS:
                edge = column
        if edge is None:
            continue
        # edge is the last body pixel found scanning in the chosen order; walk outward from it
        x, y = edge, row
        for step in range(4):
            x += side
            y += (-1 if (step + slot) % 2 == 0 else 1) * (1 if step < 3 else 0)
            glyph = 'C' if step == 0 else ('c' if step < 3 else 'D')
            if canvas.get(x, y) in (KEY, 'o', 'z'):
                canvas.put(x, y, glyph)
    # interior sparks between feathers
    for slot in range(1):
        spark_x = int(origin_x + (-5, 3, 6, -3, 1, -6)[(pose.bolt_phase * 5 + slot) % 6])
        spark_y = int(origin_y + (-6, -9, -2, 2, -4, 4)[(pose.bolt_phase * 3 + slot) % 6])
        if (
            canvas.get(spark_x, spark_y) in BODY_GLYPHS
            and canvas.get(spark_x + 1, spark_y + 1) in BODY_GLYPHS
        ):
            canvas.put(spark_x, spark_y, '7')
            canvas.put(spark_x + 1, spark_y + 1, 'C')


ORIGIN_X = 16.0
ORIGIN_Y = 19.0


def draw(
    direction: str, pose: Pose | None = None, *, finish: bool = True
) -> tuple[Canvas, float, float]:
    pose = pose or Pose()
    yaw = YAW[direction]
    origin_x = ORIGIN_X + pose.body_dx
    origin_y = ORIGIN_Y + pose.body_dy
    grid = cast(model(pose, yaw), yaw, origin_x, origin_y, pose.model_scale, pose.shade)
    canvas = Canvas(grid)
    if finish:
        canvas.outline()
        if pose.shadow > 0:
            canvas.shadow(ORIGIN_X + pose.shadow_dx, 29, 7.0 * pose.shadow)
        crackle(canvas, origin_x, origin_y, pose)
    return canvas, origin_x, origin_y


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    return draw(direction, pose)[0].rows()


# --- props and helpers for the emotes -------------------------------------------------------
def stamp(canvas: Canvas, left: int, top: int, bitmap: list[str], *, outline: bool = True) -> None:
    """Draw a small bitmap ('.' is clear) with a dark outline behind it."""
    cells = {
        (left + column, top + row): glyph
        for row, line in enumerate(bitmap)
        for column, glyph in enumerate(line)
        if glyph != '.'
    }
    if outline:
        for x, y in list(cells):
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if (x + dx, y + dy) not in cells and canvas.get(x + dx, y + dy) in (KEY, 'z'):
                    canvas.put(x + dx, y + dy, 'o')
    for (x, y), glyph in cells.items():
        canvas.put(x, y, glyph)


def eye_screen(pose: Pose, side: int) -> tuple[int, int]:
    """Screen pixel of an eye center for the front view (side -1 is screen left)."""
    local = np.array([side * 3.5, -0.3, 5.2])
    pivot = np.array([0.0, 2.5, 0.0])
    origin = np.array([pose.head_dx, 6.6 + pose.head_dy + 0.4 * pose.puff, 1.2])
    body_point = origin + pivot + rotation_z(pose.head_roll) @ (local - pivot)
    view_point = view_matrix(0.0) @ (body_point * pose.model_scale)
    return int(math.floor(ORIGIN_X + pose.body_dx + view_point[0])), int(
        math.floor(ORIGIN_Y + pose.body_dy - view_point[1])
    )


def head_top_screen(pose: Pose) -> tuple[int, int]:
    """Screen pixel at the top of the head puffs (front view)."""
    local = np.array([0.0, 9.0, -1.0])
    pivot = np.array([0.0, 2.5, 0.0])
    origin = np.array([pose.head_dx, 6.6 + pose.head_dy + 0.4 * pose.puff, 1.2])
    body_point = origin + pivot + rotation_z(pose.head_roll) @ (local - pivot)
    view_point = view_matrix(0.0) @ (body_point * pose.model_scale)
    return int(math.floor(ORIGIN_X + pose.body_dx + view_point[0])), int(
        math.floor(ORIGIN_Y + pose.body_dy - view_point[1])
    )


def emote_rows(pose: Pose, extras=None) -> list[str]:
    canvas, origin_x, origin_y = draw('s', pose)
    if extras is not None:
        extras(canvas, origin_x, origin_y)
    return canvas.rows()


def line(
    canvas: Canvas, start: tuple[int, int], end: tuple[int, int], glyph: str, *, margin: int = 1
) -> None:
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for step in range(steps + 1):
        x = round(start[0] + (end[0] - start[0]) * step / steps)
        y = round(start[1] + (end[1] - start[1]) * step / steps)
        canvas.put(x, y, glyph, margin=margin)


HEART = ['.g.g.', 'gGggg', 'ggggg', '.ggg.', '..g..']
HEART_SMALL = ['g.g', 'ggg', '.g.']
EXCLAMATION = ['YY', 'Yj', 'YY', 'YY', '..', 'YY']
QUESTION = ['.kkk.', 'kK..k', '....k', '..kk.', '..k..', '.....', '..k..']
Z_SMALL = ['CCC', '.c.', 'CCC']
Z_BIG = ['CCCC', '..c.', '.c..', 'CCCC']
BULB = ['..YYY..', '.YjjjY.', 'YjjjjjY', 'YjjjjjY', '.YjjjY.', '..YYY..', '...hh..', '...hh..']
