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
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from mascot_demo_art.canvas_bounds import GlyphGrid
from mascot_demo_art.drawing.canvas import NEIGHBOR_STEPS
from mascot_demo_art.drawing.geometry import CAMERA_PITCH
from mascot_demo_art.owl_sprite import DIRECTIONS, FIGURE_SIZE, TRANSPARENCY_KEY, OwlFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

type Point = tuple[float, float]
type Vector = tuple[float, float, float]
type Extras = Callable[[Canvas, Point], None]

SIZE: Final = FIGURE_SIZE
KEY: Final = TRANSPARENCY_KEY
# This owl's frame: every frame's size, its figure (0 to 31 on both axes) at the center
FRAME: Final = OwlFrame(width=42, height=36)
YAW: Final = {name: index * 45.0 for index, name in enumerate(DIRECTIONS)}

# --- palette -------------------------------------------------------------------------------
# Body slate ramp 1-7 (dark to white), wing ramp a-e, eye ramp y Y j h, cyan c C D, beak q Q,
# outline o, soft shadow z. Module glyphs are reserved per emote module below.
PALETTE: Final[Mapping[str, tuple[int, int, int, int]]] = MappingProxyType({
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
})
# Glyphs each emote module may add (the build refuses anything else).
MODULE_GLYPHS: Final = MappingProxyType({
    'locomotion': '',
    'emotes_a': 'gGkKlL',
    'emotes_b': 'nNsS',
})


BODY_RAMP: Final = '1234567'
WING_RAMP: Final = 'abdef'
EYE_RAMP: Final = 'hyYj'
BEAK_RAMP: Final = 'rqQ'

EMPTY_OR_SOFT: Final = frozenset({KEY, 'z'})
EMPTY_OR_EDGE: Final = frozenset({KEY, 'o', 'z'})
# A ray whose chord direction is shorter than this has no usable perpendicular
COLLINEAR_EPSILON: Final = 1e-6
# A lid closed past this much is drawn as a flat slit instead of an eye
LID_SHUT_THRESHOLD: Final = 0.85


# --- ray-caster ----------------------------------------------------------------------------
class Material(BaseModel):
    """A glyph ramp with a brightness bias and a dither strength."""

    model_config = ConfigDict(frozen=True, extra='forbid')
    ramp: str
    bias: float = 0.0
    dither: float = 0.0


MATERIALS: Final = {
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

# The 2x2 Bayer dither thresholds ((0, 0.5), (0.75, 0.25)) centered on zero (less 0.375)
BAYER: Final = ((-0.375, 0.125), (0.375, -0.125))

# The light direction, as a tuple so no drawing can change it (numpy takes it as is)
_RAW_LIGHT: Final = (-0.5, 0.62, 0.6)
LIGHT: Final = tuple(
    float(component) for component in np.array(_RAW_LIGHT) / np.linalg.norm(_RAW_LIGHT)
)
MODEL_SCALE: Final = 0.9


class Primitive(BaseModel):
    """One ellipsoid of the model."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra='forbid')
    center: Vector
    radii: Vector
    material: str = 'cloud'
    rotation: np.ndarray | None = None  # 3x3 matrix, local axes as columns, in body space


def rotation_z(degrees: float) -> np.ndarray:
    """Return the rotation about the z axis.

    Args:
        degrees: The angle.

    Returns:
        A 3x3 matrix.

    """
    angle = math.radians(degrees)
    cosine, sine = math.cos(angle), math.sin(angle)
    return np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])


def frame_from_axes(*, long_axis: np.ndarray, hint: np.ndarray) -> np.ndarray:
    """Return orthonormal columns: long axis, thin axis, chord axis (hint made perpendicular).

    Args:
        long_axis: The axis the shape stretches along.
        hint: A direction the chord axis should lie near.

    Returns:
        A 3x3 matrix whose columns are the axes.

    """
    unit_axis = long_axis / np.linalg.norm(long_axis)
    chord: np.ndarray = hint - np.dot(hint, unit_axis) * unit_axis
    if np.linalg.norm(chord) < COLLINEAR_EPSILON:
        chord = np.array([1.0, 0.0, 0.0]) - unit_axis[0] * unit_axis
    chord_norm = float(np.linalg.norm(chord))
    unit_chord: np.ndarray = chord / chord_norm
    thin: np.ndarray = np.cross(unit_axis, unit_chord)
    return np.column_stack([unit_axis, thin, unit_chord])


def segment(*, start: Vector, end: Vector, thickness: float, material: str) -> Primitive:
    """Return a stretched ellipsoid from one point to another.

    Args:
        start: One end.
        end: The other end.
        thickness: How thick it is.
        material: The material name.

    Returns:
        The ellipsoid.

    """
    start_vector, end_vector = np.array(start, float), np.array(end, float)
    axis = end_vector - start_vector
    length = float(np.linalg.norm(axis))
    frame = frame_from_axes(
        long_axis=axis,
        hint=np.array([0.0, 0.0, 1.0]) if abs(axis[2]) < 0.9 * length else np.array([1.0, 0, 0]),
    )
    center = (start_vector + end_vector) / 2
    return Primitive(
        center=tuple(center),
        radii=(length / 2 + thickness * 0.6, thickness, thickness * 0.8),
        material=material,
        rotation=frame,
    )


def view_matrix(yaw_degrees: float) -> np.ndarray:
    """Return the matrix from body space to view space.

    Args:
        yaw_degrees: How far the owl is turned.

    Returns:
        A 3x3 matrix.

    """
    yaw = math.radians(yaw_degrees)
    cosine, sine = math.cos(yaw), math.sin(yaw)
    yaw_matrix = np.array([[cosine, 0.0, sine], [0.0, 1.0, 0.0], [-sine, 0.0, cosine]])
    pitch_matrix = np.array([
        [1.0, 0.0, 0.0],
        [0.0, math.cos(CAMERA_PITCH), -math.sin(CAMERA_PITCH)],
        [0.0, math.sin(CAMERA_PITCH), math.cos(CAMERA_PITCH)],
    ])
    return pitch_matrix @ yaw_matrix


def _local_frame(
    *, primitive: Primitive, view: np.ndarray, scale: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return a primitive's local-to-view matrix, view-space center and scaled radii."""
    local_to_body = np.eye(3) if primitive.rotation is None else primitive.rotation
    local_to_view = view @ local_to_body
    center_view = view @ (np.array(primitive.center) * scale)
    radii = np.array(primitive.radii) * scale
    return local_to_view, center_view, radii


def _intersect(
    *,
    local_to_view: np.ndarray,
    center_view: np.ndarray,
    radii: np.ndarray,
    pixel_x: np.ndarray,
    pixel_y: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return where each pixel's ray meets the ellipsoid: (a_vectors, b_vector, t_values, hit)."""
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
    return a_vectors, b_vector, t_values, hit


def _surface_normals(
    *,
    local_to_view: np.ndarray,
    radii: np.ndarray,
    a_vectors: np.ndarray,
    b_vector: np.ndarray,
    t_values: np.ndarray,
) -> np.ndarray:
    """Return the unit surface normal, in view space, at every pixel's hit."""
    local_points = (a_vectors + t_values[..., None] * b_vector) * radii
    normals_local = local_points / radii**2
    normals_view = normals_local @ local_to_view.T
    normals_view /= np.linalg.norm(normals_view, axis=-1, keepdims=True) + 1e-9
    return normals_view


class _Hits(BaseModel):
    """The pixels one primitive covers in front of what is already drawn."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True, extra='forbid')
    closer: np.ndarray
    hit_depth: np.ndarray
    normals_view: np.ndarray


def _primitive_hits(
    *,
    primitive: Primitive,
    view: np.ndarray,
    pixel_grid: tuple[np.ndarray, np.ndarray],
    scale: float,
    depth: np.ndarray,
) -> _Hits | None:
    """Return the pixels a primitive wins over ``depth``, or None if it wins none."""
    pixel_x, pixel_y = pixel_grid
    local_to_view, center_view, radii = _local_frame(primitive=primitive, view=view, scale=scale)
    a_vectors, b_vector, t_values, hit = _intersect(
        local_to_view=local_to_view,
        center_view=center_view,
        radii=radii,
        pixel_x=pixel_x,
        pixel_y=pixel_y,
    )
    # depth along view z: t is measured from the center plane, so depth = center z + t
    hit_depth = center_view[2] + t_values
    closer = hit & (hit_depth > depth)
    if not closer.any():
        return None
    normals_view = _surface_normals(
        local_to_view=local_to_view,
        radii=radii,
        a_vectors=a_vectors,
        b_vector=b_vector,
        t_values=t_values,
    )
    return _Hits(closer=closer, hit_depth=hit_depth, normals_view=normals_view)


def _ramp_glyph(*, material: Material, brightness: float, row: int, column: int) -> str:
    """Return the glyph of a material's ramp for a brightness, dithered by the pixel's cell."""
    count = len(material.ramp)
    if count == 1:
        return material.ramp
    threshold = BAYER[row % 2][column % 2] * material.dither
    index = int(brightness * (count - 1) + 0.5 + threshold)
    return material.ramp[max(0, min(count - 1, index))]


def cast(
    primitives: list[Primitive],
    *,
    yaw_degrees: float,
    origin: Point,
    scale: float = MODEL_SCALE,
    shade: float = 0.0,
) -> GlyphGrid:
    """Ray-cast ellipsoids orthographically, one ray per pixel of the canvas.

    Args:
        primitives: The ellipsoids.
        yaw_degrees: How far the owl is turned.
        origin: Where the body origin lands on the screen.
        scale: The model scale.
        shade: A global brightness shift.

    Returns:
        The canvas's glyphs (the key where empty): Tempest's frame, unless a measurement grows it.

    """
    grid = GlyphGrid(fill=KEY, frame=FRAME)
    view = view_matrix(yaw_degrees)
    columns = np.arange(grid.low_x, grid.high_x) + 0.5 - origin[0]
    rows = origin[1] - (np.arange(grid.low_y, grid.high_y) + 0.5)
    pixel_grid = np.meshgrid(columns, rows)
    depth = np.full((len(rows), len(columns)), -1e9)
    for primitive in primitives:
        hits = _primitive_hits(
            primitive=primitive,
            view=view,
            pixel_grid=(pixel_grid[0], pixel_grid[1]),
            scale=scale,
            depth=depth,
        )
        if hits is None:
            continue
        material = MATERIALS[primitive.material]
        for row, column in zip(*np.nonzero(hits.closer), strict=True):
            depth[row, column] = hits.hit_depth[row, column]
            lambert = max(0.0, float(hits.normals_view[row, column] @ LIGHT))
            brightness = 0.14 + 0.72 * lambert + material.bias + shade
            x = int(column) + grid.low_x
            y = int(row) + grid.low_y
            grid.set(
                x=x,
                y=y,
                glyph=_ramp_glyph(material=material, brightness=brightness, row=y, column=x),
            )
    return grid


# --- pose ----------------------------------------------------------------------------------
# How the wings are drawn: folded at the sides or spread
type WingMode = Literal['fold', 'spread']


class Pose(BaseModel):
    """Everything that varies from frame to frame."""

    model_config = ConfigDict(frozen=True, extra='forbid')
    body_offset_x: float = 0.0
    body_offset_y: float = 0.0
    head_offset_y: float = 0.0
    head_roll: float = 0.0  # degrees about the facing axis (tilt)
    head_offset_x: float = 0.0
    puff: float = 0.0  # extra fluff 0..1 (breathing)
    lid_left: float = 0.0  # 0 open .. 1 shut
    lid_right: float = 0.0
    # Scales and the wing chord divide geometry: a zero or negative one is refused
    eye_scale: float = Field(default=1.0, gt=0)
    look_x: float = 0.0
    look_y: float = 0.0
    brow_left: float = 0.0  # degrees, positive = scowl (inner end low)
    brow_right: float = 0.0
    brow_lift: float = 0.0
    beak_open: float = 0.0
    wing_mode: WingMode = 'fold'  # fold or spread
    wing_angle_left: float = -82.0  # degrees, positive up
    wing_angle_right: float = -82.0
    wing_length: float = 8.0
    wing_chord: float = Field(default=4.6, gt=0)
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
    body_scale: float = Field(default=1.0, gt=0)
    model_scale: float = Field(default=MODEL_SCALE, gt=0)
    shade: float = 0.0  # global brightness shift: negative gloom, positive flash
    shadow: float = 1.0  # 0 none
    shadow_offset_x: float = 0.0
    bolt_phase: int = 0
    bolt_count: int = 2
    chest_glow: bool = True


def lump(
    center: Vector, radius: float, *, material: str = 'cloud', squash: float = 1.0
) -> Primitive:
    """Return a round cloud lump.

    Args:
        center: Where it sits.
        radius: Its radius.
        material: The material name.
        squash: How much its height is scaled.

    Returns:
        The ellipsoid.

    """
    return Primitive(center=center, radii=(radius, radius * squash, radius), material=material)


def surface_z(*, x: float, y: float, front: bool) -> float:
    """Return the body front/back surface z for the main body ellipsoid, for decals.

    Args:
        x: Across the body.
        y: Up the body.
        front: Whether to take the front surface (else the back).

    Returns:
        The z of the surface.

    """
    value = 1.0 - (x / 8.4) ** 2 - (y / 7.4) ** 2
    z = 7.0 * math.sqrt(max(value, 0.05))
    return z if front else -z


def body_primitives(pose: Pose) -> list[Primitive]:
    """Return the cloud body's ellipsoids.

    Args:
        pose: The pose.

    Returns:
        The ellipsoids.

    """
    puff = pose.puff
    scale = pose.body_scale
    return [
        Primitive(
            center=(0, 0, 0),
            radii=(8.4 * scale + 0.4 * puff, 7.4 * scale + 0.3 * puff, 7.0 * scale + 0.3 * puff),
        ),
        lump((-6.4 * scale, -3.2, 1.0), 4.4 + 0.3 * puff),
        lump((6.4 * scale, -3.2, 1.0), 4.4 + 0.3 * puff),
        lump((-4.0, -5.0, -2.0), 3.4),
        lump((4.0, -5.0, -2.0), 3.4),
        lump((0, -5.2, 2.0), 4.6, squash=0.7),
        Primitive(center=(0, -2.8, 3.6), radii=(5.0, 4.8, 3.6), material='light'),
    ]


def _eye_primitives(*, pose: Pose, side: int, lid: float, brow: float) -> list[Primitive]:
    """Return one eye's ellipsoids (the eye or its shut lid, the pupil, the brow)."""
    eye_height = 2.9 * pose.eye_scale
    eye_width = 2.7 * pose.eye_scale
    parts: list[Primitive] = []
    # the screen-left eye sits at -x; brow tilt is mirrored so a scowl points down at the beak
    center_x = side * 3.5
    open_height = max(0.35, eye_height * (1.0 - 0.9 * lid))
    eye_y = -0.3 - (eye_height - open_height) * 0.2
    if lid > LID_SHUT_THRESHOLD:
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
    brow_center_y = 3.0 + pose.brow_lift - lid * 1.2
    parts.append(
        Primitive(
            center=(center_x, brow_center_y, 5.1),
            radii=(3.5, 0.9, 1.8),
            material='dark',
            rotation=rotation_z(brow_angle),
        )
    )
    return parts


def head_primitives(pose: Pose) -> list[Primitive]:
    """Return the head's ellipsoids in head-local coordinates (origin at the head center).

    Args:
        pose: The pose.

    Returns:
        The ellipsoids.

    """
    crest = pose.crest_lift
    sway = pose.crest_sway
    parts = [
        Primitive(center=(0, 0, 0), radii=(8.6, 5.7, 6.4)),
        lump((-4.4 + sway * 0.4, 4.6 + crest, -0.5), 3.6, material='light'),
        lump((4.4 + sway * 0.4, 4.6 + crest, -0.5), 3.6, material='light'),
        lump((0.0 + sway, 5.9 + crest, -1.6), 3.5, material='light'),
        lump((-6.4, -2.4, 0.8), 3.1),
        lump((6.4, -2.4, 0.8), 3.1),
        Primitive(center=(0, -0.4, 4.0), radii=(6.8, 4.7, 2.8), material='light'),
    ]
    for side, lid, brow in (
        (-1, pose.lid_left, pose.brow_left),
        (1, pose.lid_right, pose.brow_right),
    ):
        parts.extend(_eye_primitives(pose=pose, side=side, lid=lid, brow=brow))
    parts.append(Primitive(center=(0, -2.5, 7.3), radii=(1.25, 1.4, 1.5), material='beak'))
    if pose.beak_open > 0:
        parts.append(
            Primitive(
                center=(0, -3.4 - pose.beak_open, 7.0), radii=(1.0, 0.8, 1.2), material='beak'
            )
        )
    return parts


class _WingGeometry(BaseModel):
    """One wing's placement: where it starts, which way it points, how long, its axes."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True, extra='forbid')
    shoulder: np.ndarray
    direction: np.ndarray
    length: float
    frame: np.ndarray


def _wing_frame(*, direction: np.ndarray, yaw_degrees: float, spread: bool) -> np.ndarray:
    """Return a wing's axes: a spread wing is a billboard facing the camera, else folded."""
    if not spread:
        return frame_from_axes(long_axis=direction, hint=np.array([0.0, 0.0, 1.0]))
    # a billboard wing: its broad face turns toward the camera in every direction, so the
    # stroke keeps its width from the front, the side and from behind
    camera_in_body: np.ndarray = view_matrix(yaw_degrees).T @ np.array([0.0, 0.0, 1.0])
    thin: np.ndarray = camera_in_body - np.dot(camera_in_body, direction) * direction
    thin_norm = float(np.linalg.norm(thin))
    thin_unit: np.ndarray = thin / thin_norm
    chord_axis: np.ndarray = np.cross(direction, thin_unit)
    return np.column_stack([direction, thin_unit, chord_axis])


def _spread_wing_streaks(
    geometry: _WingGeometry, *, yaw_degrees: float, wing_chord: float
) -> list[Primitive]:
    """Return the light and dark streaks along a spread wing."""
    shoulder, direction, length, frame = (
        geometry.shoulder,
        geometry.direction,
        geometry.length,
        geometry.frame,
    )
    chord_up = frame[:, 2] * (1.0 if (view_matrix(yaw_degrees) @ frame[:, 2])[1] >= 0 else -1.0)
    streaks: list[Primitive] = []
    for chord_offset, streak_material, streak_length in (
        (0.62, 'wingedge', 0.5),
        (-0.1, 'dark', 0.4),
        (-0.55, 'dark', 0.34),
    ):
        center = (
            shoulder
            + direction * length * (0.5 + 0.08 * (1 - streak_length))
            + chord_up * chord_offset * wing_chord
            + frame[:, 1] * 1.2
        )
        streaks.append(
            Primitive(
                center=tuple(center),
                radii=(length * streak_length, 0.9, 0.9),
                material=streak_material,
                rotation=frame,
            )
        )
    return streaks


def _wing_edge_and_tips(geometry: _WingGeometry, *, wing_chord: float) -> list[Primitive]:
    """Return a lighter leading edge and three ragged primary tips."""
    shoulder, direction, length, frame = (
        geometry.shoulder,
        geometry.direction,
        geometry.length,
        geometry.frame,
    )
    result = [
        Primitive(
            center=tuple(shoulder + direction * (length * 0.45) + np.array([0, 0.3, 1.8])),
            radii=(length / 2 - 0.4, 0.9, 1.2),
            material='wingedge',
            rotation=frame,
        )
    ]
    chord_axis = frame[:, 2]
    for offset in (-1.0, 0.0, 1.0):
        tip = shoulder + direction * (length - 0.4) + chord_axis * offset * wing_chord * 0.55
        result.append(
            Primitive(
                center=tuple(tip + direction * 0.4),
                radii=(2.2, 1.0, 1.1),
                material='wingedge',
                rotation=frame,
            )
        )
    return result


def wing_primitives(pose: Pose, yaw_degrees: float) -> list[Primitive]:
    """Return both wings' ellipsoids.

    Args:
        pose: The pose.
        yaw_degrees: How far the owl is turned.

    Returns:
        The ellipsoids.

    """
    result: list[Primitive] = []
    spread = pose.wing_mode == 'spread'
    sine_yaw = abs(math.sin(math.radians(yaw_degrees)))
    sweep_degrees = (18.0 + 62.0 * sine_yaw + pose.wing_sweep) if spread else 8.0
    for side, angle in ((-1, pose.wing_angle_left), (1, pose.wing_angle_right)):
        angle_radians, sweep = math.radians(angle), math.radians(sweep_degrees)
        direction = np.array([
            side * math.cos(angle_radians) * math.cos(sweep),
            math.sin(angle_radians),
            -math.cos(angle_radians) * math.sin(sweep),
        ])
        length = pose.wing_length * (1.0 + 0.4 * sine_yaw if spread else 1.0)
        frame = _wing_frame(direction=direction, yaw_degrees=yaw_degrees, spread=spread)
        shoulder = np.array([side * pose.wing_shoulder, 1.4, -0.4])
        center = shoulder + direction * (length / 2)
        result.append(
            Primitive(
                center=tuple(center),
                radii=(length / 2 + 0.6, 1.7, pose.wing_chord),
                material='wing',
                rotation=frame,
            )
        )
        geometry = _WingGeometry(shoulder=shoulder, direction=direction, length=length, frame=frame)
        if spread:
            result.extend(
                _spread_wing_streaks(geometry, yaw_degrees=yaw_degrees, wing_chord=pose.wing_chord)
            )
        result.extend(_wing_edge_and_tips(geometry, wing_chord=pose.wing_chord))
    return result


def foot_primitives(pose: Pose) -> list[Primitive]:
    """Return the feet's ellipsoids.

    Args:
        pose: The pose.

    Returns:
        The ellipsoids (none when the feet are hidden).

    """
    if not pose.feet:
        return []
    return [
        Primitive(
            center=(side * 3.2, -8.1 + lift, 3.2 + step), radii=(1.9, 0.9, 2.6), material='foot'
        )
        for side, step, lift in (
            (-1, pose.foot_left, pose.foot_lift_left),
            (1, pose.foot_right, pose.foot_lift_right),
        )
    ]


def tail_primitives(pose: Pose) -> list[Primitive]:
    """Return the zigzag lightning bolt that hangs behind and below the cloud: the tail.

    Args:
        pose: The pose.

    Returns:
        The ellipsoids.

    """
    swing, lift = pose.tail_swing, pose.tail_lift
    points = [
        (0.0, -3.0 + lift, -6.4),
        (2.4 + swing, -5.4 + lift, -7.8),
        (-0.8 + swing, -6.2 + lift, -8.8),
        (2.0 + swing * 1.5, -9.0 + lift * 0.5, -9.6),
    ]
    result: list[Primitive] = []
    for index in range(len(points) - 1):
        material = 'bolt_white' if index % 2 == 0 else 'bolt_cyan'
        result.append(
            segment(
                start=points[index],
                end=points[index + 1],
                thickness=1.5 - 0.2 * index,
                material=material,
            )
        )
    return result


def _decal_segment(
    *, start: Point, end: Point, front: bool, thickness: float, material: str
) -> Primitive:
    """Return a bolt segment lying just off the body's front or back surface."""
    standoff = 0.5 if front else -0.5
    return segment(
        start=(start[0], start[1], surface_z(x=start[0], y=start[1], front=front) + standoff),
        end=(end[0], end[1], surface_z(x=end[0], y=end[1], front=front) + standoff),
        thickness=thickness,
        material=material,
    )


def decal_primitives() -> list[Primitive]:
    """Return the lucid cyan bolt on the chest and a bigger one down the back.

    Returns:
        The ellipsoids.

    """
    chest = [(1.2, -0.2), (-0.6, -2.4), (1.0, -2.8), (-1.0, -5.4)]
    result = [
        _decal_segment(
            start=chest[index],
            end=chest[index + 1],
            front=True,
            thickness=0.7,
            material='bolt_cyan',
        )
        for index in range(len(chest) - 1)
    ]
    back = [(0.8, 3.6), (-2.2, 0.8), (1.8, -0.4), (-1.6, -3.4), (1.2, -5.2)]
    for index in range(len(back) - 1):
        material = 'bolt_white' if index % 2 else 'bolt_cyan'
        result.append(
            _decal_segment(
                start=back[index],
                end=back[index + 1],
                front=False,
                thickness=0.9,
                material=material,
            )
        )
    return result


def transform_head(parts: list[Primitive], pose: Pose) -> list[Primitive]:
    """Move head-local ellipsoids onto the body: roll, then place.

    Args:
        parts: The head's ellipsoids, head-local.
        pose: The pose.

    Returns:
        The ellipsoids in body space.

    """
    pivot = np.array([0.0, 2.5, 0.0])
    head_origin = np.array([
        0.0 + pose.head_offset_x,
        6.6 + pose.head_offset_y + 0.4 * pose.puff,
        1.2,
    ])
    roll = rotation_z(pose.head_roll)
    moved: list[Primitive] = []
    for part in parts:
        local = np.array(part.center)
        center = head_origin + pivot + roll @ (local - pivot)
        rotation = roll if part.rotation is None else roll @ part.rotation
        moved.append(
            Primitive(
                center=tuple(center), radii=part.radii, material=part.material, rotation=rotation
            )
        )
    return moved


def model(pose: Pose, yaw_degrees: float) -> list[Primitive]:
    """Return the whole owl's ellipsoids.

    Args:
        pose: The pose.
        yaw_degrees: How far the owl is turned.

    Returns:
        The ellipsoids.

    """
    parts: list[Primitive] = []
    parts += tail_primitives(pose)
    parts += foot_primitives(pose)
    parts += body_primitives(pose)
    parts += decal_primitives()
    parts += wing_primitives(pose, yaw_degrees)
    parts += transform_head(head_primitives(pose), pose)
    return parts


# --- 2D finishing --------------------------------------------------------------------------
class Canvas:
    """The glyph grid (Tempest's frame) the ray-caster fills and the emotes draw on."""

    def __init__(self, grid: GlyphGrid) -> None:
        """Wrap the ray-caster's glyphs (a ``canvas_bounds.GlyphGrid``, which bounds every paint).

        Args:
            grid: The glyphs.

        """
        self.grid = grid

    def get(self, *, x: int, y: int) -> str:
        """Return the glyph at a cell (the key outside the canvas).

        Args:
            x: The column.
            y: The row.

        Returns:
            The glyph.

        """
        return self.grid.get(x=x, y=y)

    def put(self, *, x: int, y: int, glyph: str, margin: int = 1, only_empty: bool = False) -> None:
        """Set a cell, unless it is within the margin or (with ``only_empty``) already drawn.

        Args:
            x: The column.
            y: The row.
            glyph: The glyph to set.
            margin: How many cells at each edge stay untouched.
            only_empty: Whether to leave a drawn cell alone.

        """
        on_frame = 0 <= x < SIZE and 0 <= y < SIZE
        inside_margin = margin <= x < SIZE - margin and margin <= y < SIZE - margin
        if on_frame and not inside_margin:
            # The owl's own rule: the frame's outer cells stay clear (a paint off the frame is the
            # canvas's to drop, and to record while measured)
            return
        if only_empty and self.grid.get(x=x, y=y) != KEY:
            return
        self.grid.set(x=x, y=y, glyph=glyph)

    def outline(self) -> None:
        """Draw a dark outline around the silhouette."""
        marked = [
            (x, y)
            for x, y in self.grid.cells()
            if self.grid.get(x=x, y=y) == KEY
            and any(
                self.get(x=x + step_x, y=y + step_y) not in EMPTY_OR_EDGE
                for step_x, step_y in NEIGHBOR_STEPS
            )
        ]
        for x, y in marked:
            self.grid.set(x=x, y=y, glyph='o')

    def shadow(self, *, center_x: float, row: int, half_width: float) -> None:
        """Draw the soft ground shadow.

        Args:
            center_x: Its middle column.
            row: Its first row.
            half_width: Half its width on the first row.

        """
        for y_offset, factor in ((0, 1.0), (1, 0.7)):
            half = round(half_width * factor)
            for x in range(int(center_x) - half, int(center_x) + half + 1):
                self.put(x=x, y=row + y_offset, glyph='z', only_empty=True, margin=0)

    def rows(self) -> list[str]:
        """Return the grid as strings.

        Returns:
            One string per row.

        """
        return self.grid.rows()


BODY_GLYPHS: Final = frozenset(BODY_RAMP) | frozenset(WING_RAMP)

# Bolt crackle: the starting rows (relative to the body origin) for each phase of the flicker.
CRACKLE_ROWS: Final = ((-9, 0), (-5, 3), (-1, 5), (-7, -2), (2, 6), (-3, 4))
# An arc steps this many times with a sideways zigzag, then runs straight
CRACKLE_ZIGZAG_STEPS: Final = 3
CRACKLE_SPARK_COLUMNS: Final = (-5, 3, 6, -3, 1, -6)
CRACKLE_SPARK_ROWS: Final = (-6, -9, -2, 2, -4, 4)


def crackle(canvas: Canvas, *, origin: Point, pose: Pose) -> None:
    """Draw lightning arcs jumping from the silhouette edge outward, different rows each frame.

    Args:
        canvas: The canvas.
        origin: Where the body origin lands on the screen.
        pose: The pose.

    """
    origin_x, origin_y = origin
    if pose.bolt_count <= 0:
        return
    for slot in range(pose.bolt_count):
        row_offset_pair = CRACKLE_ROWS[(pose.bolt_phase + slot * 2) % len(CRACKLE_ROWS)]
        row = int(origin_y + row_offset_pair[0])
        side = -1 if (pose.bolt_phase + slot) % 2 == 0 else 1
        grid = canvas.grid
        columns = grid.columns() if side == 1 else reversed(grid.columns())
        edge = None
        for column in columns:
            if canvas.get(x=column, y=row) in BODY_GLYPHS:
                edge = column
        if edge is None:
            continue
        # edge is the last body pixel found scanning in the chosen order; walk outward from it
        x, y = edge, row
        for step in range(4):
            x += side
            y += (-1 if (step + slot) % 2 == 0 else 1) * (1 if step < CRACKLE_ZIGZAG_STEPS else 0)
            glyph = 'C' if step == 0 else ('c' if step < CRACKLE_ZIGZAG_STEPS else 'D')
            if canvas.get(x=x, y=y) in EMPTY_OR_EDGE:
                canvas.put(x=x, y=y, glyph=glyph)
    # interior sparks between feathers
    spark_x = int(origin_x + CRACKLE_SPARK_COLUMNS[(pose.bolt_phase * 5) % 6])
    spark_y = int(origin_y + CRACKLE_SPARK_ROWS[(pose.bolt_phase * 3) % 6])
    if (
        canvas.get(x=spark_x, y=spark_y) in BODY_GLYPHS
        and canvas.get(x=spark_x + 1, y=spark_y + 1) in BODY_GLYPHS
    ):
        canvas.put(x=spark_x, y=spark_y, glyph='7')
        canvas.put(x=spark_x + 1, y=spark_y + 1, glyph='C')


ORIGIN_X: Final = 16.0
ORIGIN_Y: Final = 19.0
SHADOW_ROW: Final = 29
SHADOW_HALF_WIDTH: Final = 7.0


def draw(direction: str, pose: Pose | None = None, *, finish: bool = True) -> tuple[Canvas, Point]:
    """Draw the owl facing one direction.

    Args:
        direction: One of ``DIRECTIONS``.
        pose: The pose (the default pose when None).
        finish: Whether to add the outline, shadow and crackle.

    Returns:
        The canvas and where the body origin landed on it.

    """
    pose = pose or Pose()
    yaw = YAW[direction]
    origin = (ORIGIN_X + pose.body_offset_x, ORIGIN_Y + pose.body_offset_y)
    grid = cast(
        model(pose, yaw), yaw_degrees=yaw, origin=origin, scale=pose.model_scale, shade=pose.shade
    )
    canvas = Canvas(grid)
    if finish:
        canvas.outline()
        if pose.shadow > 0:
            canvas.shadow(
                center_x=ORIGIN_X + pose.shadow_offset_x,
                row=SHADOW_ROW,
                half_width=SHADOW_HALF_WIDTH * pose.shadow,
            )
        crackle(canvas, origin=origin, pose=pose)
    return canvas, origin


def owl_rows(direction: str, pose: Pose | None = None) -> list[str]:
    """Return the owl's frame facing one direction, as its rows.

    Args:
        direction: One of ``DIRECTIONS``.
        pose: The pose (the default pose when None).

    Returns:
        The rows.

    """
    return draw(direction, pose)[0].rows()


# --- props and helpers for the emotes -------------------------------------------------------
def stamp(canvas: Canvas, *, left: int, top: int, bitmap: list[str], outline: bool = True) -> None:
    """Draw a small bitmap ('.' is clear) with a dark outline behind it.

    Args:
        canvas: The canvas.
        left: The bitmap's left column.
        top: The bitmap's top row.
        bitmap: Rows of glyphs.
        outline: Whether to outline it.

    """
    cells = {
        (left + column, top + row): glyph
        for row, line in enumerate(bitmap)
        for column, glyph in enumerate(line)
        if glyph != '.'
    }
    if outline:
        for x, y in list(cells):
            for step_x, step_y in NEIGHBOR_STEPS:
                neighbor_x, neighbor_y = x + step_x, y + step_y
                if (neighbor_x, neighbor_y) not in cells and canvas.get(
                    x=neighbor_x, y=neighbor_y
                ) in EMPTY_OR_SOFT:
                    canvas.put(x=neighbor_x, y=neighbor_y, glyph='o')
    for (x, y), glyph in cells.items():
        canvas.put(x=x, y=y, glyph=glyph)


def _front_view_pixel(pose: Pose, local: np.ndarray) -> tuple[int, int]:
    """Return the screen pixel of a head-local point for the front view."""
    pivot = np.array([0.0, 2.5, 0.0])
    origin = np.array([pose.head_offset_x, 6.6 + pose.head_offset_y + 0.4 * pose.puff, 1.2])
    body_point = origin + pivot + rotation_z(pose.head_roll) @ (local - pivot)
    view_point = view_matrix(0.0) @ (body_point * pose.model_scale)
    return (
        math.floor(ORIGIN_X + pose.body_offset_x + view_point[0]),
        math.floor(ORIGIN_Y + pose.body_offset_y - view_point[1]),
    )


def eye_screen(pose: Pose, side: int) -> tuple[int, int]:
    """Return the screen pixel of an eye center for the front view.

    Args:
        pose: The pose.
        side: -1 for the screen-left eye, 1 for the other.

    Returns:
        The column and row.

    """
    return _front_view_pixel(pose, np.array([side * 3.5, -0.3, 5.2]))


def emote_rows(pose: Pose, extras: Extras | None = None) -> list[str]:
    """Return the front-facing owl's rows with an emote's extra drawing on top.

    Args:
        pose: The pose.
        extras: Draws on the canvas, given it and the body origin.

    Returns:
        The rows.

    """
    canvas, origin = draw('s', pose)
    if extras is not None:
        extras(canvas, origin)
    return canvas.rows()


def line(
    canvas: Canvas, *, start: tuple[int, int], end: tuple[int, int], glyph: str, margin: int = 1
) -> None:
    """Draw a straight line of one glyph.

    Args:
        canvas: The canvas.
        start: Its first cell.
        end: Its last cell.
        glyph: The glyph.
        margin: How many cells at each edge stay untouched.

    """
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for step in range(steps + 1):
        x = round(start[0] + (end[0] - start[0]) * step / steps)
        y = round(start[1] + (end[1] - start[1]) * step / steps)
        canvas.put(x=x, y=y, glyph=glyph, margin=margin)


HEART: Final = ['.g.g.', 'gGggg', 'ggggg', '.ggg.', '..g..']
HEART_SMALL: Final = ['g.g', 'ggg', '.g.']
EXCLAMATION: Final = ['YY', 'Yj', 'YY', 'YY', '..', 'YY']
QUESTION: Final = ['.kkk.', 'kK..k', '....k', '..kk.', '..k..', '.....', '..k..']
Z_SMALL: Final = ['CCC', '.c.', 'CCC']
Z_BIG: Final = ['CCCC', '..c.', '.c..', 'CCCC']
BULB: Final = [
    '..YYY..',
    '.YjjjY.',
    'YjjjjjY',
    'YjjjjjY',
    '.YjjjY.',
    '..YYY..',
    '...hh..',
    '...hh..',
]
