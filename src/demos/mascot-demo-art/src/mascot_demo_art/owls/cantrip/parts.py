"""Cantrip's parts and palette.

Cantrip is a small owlet in an oversized crimson wizard hat.  Every body part is an ellipsoid,
ray-cast (``raycast``) orthographically from a three-quarter top-down camera with a z-buffer, so
all eight directions come from one 3D model turned by the facing angle: the west directions are
lit from the upper left rather than mirrored, and the back views show the real back (tail,
scalloped shoulders, the hat's back star).  Eyes, beak, blush and hat stars are features placed
on 3D surface points, so they sit correctly (and vanish when turned away).

Build the sprite file with ``uv run python -m mascot_demo_art.build cantrip``.
"""

import math
from collections.abc import Callable, Sequence
from types import MappingProxyType
from typing import Any, Final, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from mascot_demo_art.owls.cantrip.canvas import KEY

type FloatArray = NDArray[np.floating[Any]]
type BooleanArray = NDArray[np.bool_]
type GlyphArray = NDArray[np.str_]
type IntegerArray = NDArray[np.intp]
type Vector = Sequence[float] | FloatArray

# Azimuth of the facing direction: 0 faces the viewer, 90 faces screen-right, 180 faces away.
THETA: Final = {'s': 0, 'se': 45, 'e': 90, 'ne': 135, 'n': 180, 'nw': -135, 'w': -90, 'sw': -45}

PALETTE: Final = MappingProxyType({
    KEY: (255, 0, 255, 255),
    'o': (0x2A, 0x0E, 0x1C, 255),  # outline
    'r': (0x6B, 0x10, 0x26, 255),
    'R': (0xA0, 0x1C, 0x37, 255),  # crimson hat ramp, dark to light
    'x': (0xD0, 0x30, 0x48, 255),
    'X': (0xF0, 0x60, 0x6A, 255),
    'g': (0x8F, 0x5F, 0x10, 255),
    'G': (0xD4, 0x9A, 0x20, 255),  # gold ramp (stars, hat band)
    'y': (0xFF, 0xD8, 0x4A, 255),
    'Y': (0xFF, 0xF4, 0xB0, 255),
    'b': (0x5A, 0x3A, 0x2C, 255),
    'B': (0x7E, 0x54, 0x38, 255),  # feather brown ramp
    'u': (0xA6, 0x7B, 0x53, 255),
    'U': (0xC9, 0xA2, 0x76, 255),
    'm': (0xAA, 0x8E, 0x70, 255),
    'M': (0xD7, 0xC0, 0x9A, 255),  # cream ramp (belly, face)
    'n': (0xEF, 0xDF, 0xBC, 255),
    'N': (0xFF, 0xF4, 0xDA, 255),
    'e': (0xB4, 0x60, 0x1C, 255),
    'E': (0xF0, 0x99, 0x2E, 255),
    'F': (0xFF, 0xC4, 0x5C, 255),  # beak and feet
    'c': (0x4F, 0xE3, 0xFF, 255),
    'C': (0xD6, 0xFC, 0xFF, 255),  # Lucid cyan, hot core
    'd': (0x1E, 0x8F, 0xB0, 255),
    'D': (0x0F, 0x4F, 0x6E, 255),  # mid and deep cyan
    'k': (0x1B, 0x10, 0x20, 255),
    'w': (0xF8, 0xF4, 0xFF, 255),  # eye dark, eye white
    's': (0x2A, 0x1A, 0x22, 110),  # ground shadow
    'z': (0x7A, 0x74, 0x80, 255),
    'Z': (0xB5, 0xAF, 0xBA, 255),  # smoke
    'p': (0xFF, 0x6F, 0xA8, 255),
    'P': (0xFF, 0xC2, 0xDA, 255),
    'q': (0xB8, 0x2E, 0x68, 255),  # hearts, blush
    't': (0x7F, 0xD0, 0xFF, 255),
    'T': (0x3A, 0x8F, 0xD0, 255),  # tears
})

ORIGIN_ROW: Final = 21.7  # screen row of the body-local origin (head and body join)
TILT: Final = 0.30  # camera pitch, radians (three-quarter top-down)
GROUND: Final = -7.6  # body-local y of the soles, anchor for squash
# The light and view directions, as tuples so no drawing can change them (numpy takes them as is)
_LIGHT_UNNORMALIZED: Final = (-0.5, 0.65, 0.58)
LIGHT: Final = tuple(
    float(component)
    for component in np.array(_LIGHT_UNNORMALIZED) / np.linalg.norm(_LIGHT_UNNORMALIZED)
)
VIEW: Final = (0.0, math.sin(TILT), math.cos(TILT))
HEAD_CENTER: Final = (0.0, 3.0, 0.3)
HEAD_RADII: Final = (7.0, 5.0, 6.0)

# Lambert values that start the second, third and fourth shade of a ramp
SHADE_EDGES: Final = [0.0, 0.38, 0.72]
# A squashed owl's brim keeps this much of its thickness
BRIM_SQUASH_SHARE: Final = 0.5
FOOT_HEIGHT: Final = -6.9
HAT_BALL_COUNT: Final = 14
# Hat balls that carry a star, with the direction the star faces; the first and the fourth are big
HAT_STAR_SITES: Final = (
    (3, (0.0, 0.15, 1.0)),
    (5, (-0.9, 0.1, 0.45)),
    (4, (0.9, 0.1, -0.5)),
    (2, (0.0, 0.2, -1.0)),
    (6, (0.4, 0.15, 1.0)),
)
BIG_STAR_BALLS: Final = frozenset({3, 2})
# Thresholds the materials compare a surface normal or a unit-sphere coordinate against
BELLY_FACING: Final = 0.05
BELLY_WIDTH: Final = 0.78
CHEVRON_CEILING: Final = 0.55
BACK_FACING: Final = -0.05
HEAD_FACE_DISC: Final = 0.5
HEAD_FACE_RIM: Final = 0.4
WING_TIP_START: Final = -0.1
BRIM_RIM: Final = 0.55
# A feather scallop is this wide of its 3.0 period and this tall of its 2.4 period
SCALLOP_WIDTH: Final = 1.1
SCALLOP_HEIGHT: Final = 1.2


def rotation_x(angle: float) -> FloatArray:
    """Return the rotation about the x axis.

    Returns:
        The 3 by 3 rotation matrix.

    """
    cosine, sine = math.cos(angle), math.sin(angle)
    return np.array([[1, 0, 0], [0, cosine, -sine], [0, sine, cosine]])


def rotation_y(angle: float) -> FloatArray:
    """Return the rotation about the y axis.

    Returns:
        The 3 by 3 rotation matrix.

    """
    cosine, sine = math.cos(angle), math.sin(angle)
    return np.array([[cosine, 0, sine], [0, 1, 0], [-sine, 0, cosine]])


def rotation_z(angle: float) -> FloatArray:
    """Return the rotation about the z axis.

    Returns:
        The 3 by 3 rotation matrix.

    """
    cosine, sine = math.cos(angle), math.sin(angle)
    return np.array([[cosine, -sine, 0], [sine, cosine, 0], [0, 0, 1]])


def radians_of(degrees: float) -> float:
    """Return an angle in radians.

    Returns:
        The angle.

    """
    return math.radians(degrees)


class Pose(BaseModel):
    """One frame's pose: where the body, hat, wings, feet, tail and face are."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str = 's'
    body_offset_x: float = 0.0
    body_offset_y: float = 0.0  # lift in pixels (flight, hops)
    squash: float = 1.0  # vertical scale anchored at the soles
    head_offset_y: float = 0.0
    hat_lift: float = 0.0  # negative: the hat slips down over the eyes
    hat_roll: float = 0.0  # degrees, lean to local +x
    hat_pitch: float = 0.0  # degrees, positive tips the crown forward
    tip_swing: float = 0.0  # extra lateral flop of the hat tip
    tip_droop: float = 0.45  # 0 stands straight, 1 flops over
    tip_back: float = 3.5  # how far the tip trails behind
    wing_angle: float = -78.0  # degrees above horizontal, -90 hangs down
    wing_left_angle: float | None = None
    wing_sweep: float = 50.0  # degrees, tips swept back
    wing_length: float = 3.7
    wing_thickness: float = 1.9
    wing_chord: float = 3.6
    wing_roll: float = 0.0
    left_foot_lift: float = 0.0
    right_foot_lift: float = 0.0
    left_foot_forward: float = 0.0
    right_foot_forward: float = 0.0
    feet: Literal['stand', 'tuck', 'dangle'] = 'stand'
    tail_lift: float = 20.0
    tail_yaw: float = 0.0
    shadow: float = 1.0
    eyes: Literal['normal', 'closed', 'happy', 'heart', 'cross', 'dizzy', 'wide', 'sparkle'] = (
        'normal'
    )
    openness: float = 1.0
    # Positive angry, negative sad. The sad slant lids the eyes at -1 (the sad emote's, and in a
    # preview); a steeper one (-2 or below) lids nothing, as eyes.lidded_glyph's formula has it
    lid_slant: float = 0.0
    look_offset_x: int = 0
    look_offset_y: int = 0
    beak_open: int = 0
    blush: int = 0
    stars: int = 1  # hat star twinkle phase 0..2
    hat_height: float = 9.0


class Surface(BaseModel):
    """The surface points of one part that a material paints: where, which way, and how lit."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    point: FloatArray  # owl-local position
    normal: FloatArray  # owl-local surface normal
    unit: FloatArray  # unit-sphere coordinates of the ellipsoid
    level: IntegerArray  # shade level, 0 dark to 3 light


type Material = Callable[[Surface], GlyphArray]


class Part(BaseModel):
    """One ellipsoid of the owl: a key naming what it is, its place and size, and its material."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    key: str
    center: FloatArray
    radii: FloatArray
    material: Material
    rotation: FloatArray


def make_part(
    key: str,
    *,
    center: Vector,
    radii: Vector,
    material: Material,
    rotation: FloatArray | None = None,
) -> Part:
    """Build a part from plain tuples or arrays.

    Returns:
        The part, unrotated unless a rotation is given.

    """
    return Part(
        key=key,
        center=np.array(center, dtype=float),
        radii=np.array(radii, dtype=float),
        material=material,
        rotation=np.eye(3) if rotation is None else rotation,
    )


def ramp(characters: str, level: IntegerArray) -> GlyphArray:
    """Pick each pixel's glyph from a four-glyph ramp by its shade level.

    Returns:
        One glyph per pixel.

    """
    return np.array(list(characters))[level]


def shade_level(lambert: FloatArray) -> IntegerArray:
    """Return each pixel's shade level (0 darkest to 3 lightest).

    Returns:
        The level per pixel.

    """
    return np.digitize(lambert, SHADE_EDGES)


# ---- materials: each takes a Surface and gives one glyph per pixel ----
def feather_scallops(point: FloatArray, offset: float = 0.0) -> BooleanArray:
    """Return where the scalloped feather pattern marks the surface.

    Returns:
        A boolean per pixel.

    """
    row = np.floor((point[:, 1] + offset) / 2.4)
    column = (point[:, 0] + (row % 2) * 1.5 + 100) % 3.0
    return (column < SCALLOP_WIDTH) & (((point[:, 1] + offset) % 2.4) < SCALLOP_HEIGHT)


def material_body(surface: Surface) -> GlyphArray:
    """Paint the body: cream belly with brown chevrons, brown back with cream spots.

    Returns:
        One glyph per pixel.

    """
    point, normal, level = surface.point, surface.normal, surface.level
    belly = (normal[:, 2] > BELLY_FACING) & (np.abs(normal[:, 0]) < BELLY_WIDTH)
    out = ramp('bBBu', level)
    cream = ramp('mMnN', level)
    chevron = feather_scallops(point) & (normal[:, 1] < CHEVRON_CEILING)
    belly_glyph = np.where(chevron, ramp('bBBu', level), cream)
    back_spot = feather_scallops(point, 1.2) & (normal[:, 2] < BACK_FACING)
    back_glyph = np.where(back_spot, ramp('uUMM', level), out)
    return np.where(belly, belly_glyph, back_glyph)


def material_head(surface: Surface) -> GlyphArray:
    """Paint the head: a cream face disc with a lighter brown rim.

    Returns:
        One glyph per pixel.

    """
    normal, level = surface.normal, surface.level
    forward = normal[:, 2] - 0.05 * normal[:, 1]
    disc = forward > HEAD_FACE_DISC
    rim = (forward > HEAD_FACE_RIM) & ~disc
    glyph = ramp('bBBu', level)
    glyph = np.where(rim, ramp('BBuu', level), glyph)
    return np.where(disc, ramp('mMnN', level), glyph)


def material_wing(side: int) -> Material:
    """Return the material of the wing on one side (-1 left, 1 right).

    Returns:
        The material.

    """

    def material(surface: Surface) -> GlyphArray:
        unit, level = surface.unit, surface.level
        outward = unit[:, 0] * side
        tip = outward > WING_TIP_START
        bar = (np.floor((unit[:, 2] + 1.0) * 2.6) % 2) == 0
        base = ramp('bbbB', level)
        return np.where(tip, np.where(bar, ramp('BuUU', level), ramp('uUMM', level)), base)

    return material


def material_tail(surface: Surface) -> GlyphArray:
    """Paint the tail: bars of brown and cream.

    Returns:
        One glyph per pixel.

    """
    bar = (np.floor((surface.unit[:, 2] + 1.0) * 2.0) % 2) == 0
    return np.where(bar, ramp('bBBu', surface.level), ramp('uUMM', surface.level))


def material_hat(surface: Surface) -> GlyphArray:
    """Paint the hat's crimson ramp.

    Returns:
        One glyph per pixel.

    """
    return ramp('rRxX', surface.level)


def material_brim(surface: Surface) -> GlyphArray:
    """Paint the brim: a darker rim around a lighter top.

    Returns:
        One glyph per pixel.

    """
    rim = np.abs(surface.unit[:, 1]) > BRIM_RIM
    return np.where(rim, ramp('rRRx', surface.level), ramp('RxxX', surface.level))


def material_gold(surface: Surface) -> GlyphArray:
    """Paint the hat band and pompon with the gold ramp.

    Returns:
        One glyph per pixel.

    """
    return ramp('gGyY', surface.level)


def material_beak(surface: Surface) -> GlyphArray:
    """Paint the beak (and the feet) with the orange ramp.

    Returns:
        One glyph per pixel.

    """
    return ramp('eEEF', surface.level)


def material_mouth(surface: Surface) -> GlyphArray:
    """Paint the open mouth's dark inside.

    Returns:
        One glyph per pixel.

    """
    return ramp('kkoo', surface.level)


def squashed_y(height: float, *, squash: float) -> float:
    """Return a body-local height after the vertical squash anchored at the soles.

    Returns:
        The squashed height.

    """
    return GROUND + (height - GROUND) * squash


def body_parts(pose: Pose) -> tuple[list[Part], tuple[float, float, float]]:
    """Return the body, head and tail, and the head's center.

    Returns:
        The three parts and the head center (the eyes and blush sit on the head).

    """
    squash = pose.squash
    body = make_part(
        'body',
        center=(0, squashed_y(-2.6, squash=squash), 0),
        radii=(6.6, 5.2 * squash, 5.9),
        material=material_body,
    )
    head_center = (
        0,
        squashed_y(HEAD_CENTER[1] + pose.head_offset_y, squash=squash),
        HEAD_CENTER[2],
    )
    head = make_part(
        'head',
        center=head_center,
        radii=(HEAD_RADII[0], HEAD_RADII[1] * squash, HEAD_RADII[2]),
        material=material_head,
    )
    tail_rotation = rotation_y(radians_of(pose.tail_yaw)) @ rotation_x(radians_of(pose.tail_lift))
    tail_center = np.array([0, squashed_y(-4.0, squash=squash), -6.2]) + np.array([
        pose.tail_yaw * 0.12,
        0,
        0,
    ])
    tail = make_part(
        'tail',
        center=tail_center,
        radii=(3.3, 1.0, 4.8),
        material=material_tail,
        rotation=tail_rotation,
    )
    return [body, head, tail], head_center


def foot_parts(pose: Pose) -> list[Part]:
    """Return the left and the right foot, placed by the pose's feet style.

    Returns:
        The two feet.

    """
    squash = pose.squash
    feet: list[Part] = []
    for side, lift, forward in (
        (-1, pose.left_foot_lift, pose.left_foot_forward),
        (1, pose.right_foot_lift, pose.right_foot_forward),
    ):
        if pose.feet == 'stand':
            center = (side * 2.7, squashed_y(FOOT_HEIGHT, squash=squash) + lift, 2.4 + forward)
            radii = (1.7, 1.0, 2.1)
        elif pose.feet == 'tuck':
            center = (side * 2.5, squashed_y(-6.5, squash=squash), 1.6)
            radii = (1.4, 0.8, 1.6)
        else:
            center = (side * 2.4, squashed_y(-7.8, squash=squash) + lift, 1.4 + forward)
            radii = (1.0, 1.6, 1.0)
        feet.append(make_part('foot', center=center, radii=radii, material=material_beak))
    return feet


def wing_parts(pose: Pose) -> list[Part]:
    """Return the left and the right wing.

    Returns:
        The two wings, left first.

    """
    shoulder_y = squashed_y(0.7, squash=pose.squash)
    wings: list[Part] = []
    for side in (-1, 1):
        angle = (
            pose.wing_angle if (side == 1 or pose.wing_left_angle is None) else pose.wing_left_angle
        )
        wing_rotation = (
            rotation_y(side * radians_of(pose.wing_sweep))
            @ rotation_z(side * radians_of(angle))
            @ rotation_x(radians_of(pose.wing_roll))
        )
        direction = wing_rotation @ np.array([side, 0.0, 0.0])
        length = pose.wing_length
        shoulder = np.array([side * 5.7, shoulder_y, -1.2])
        center = shoulder + direction * length * 0.92
        wings.append(
            make_part(
                'wing_right' if side == 1 else 'wing_left',
                center=center,
                radii=(length, pose.wing_thickness, pose.wing_chord),
                material=material_wing(side),
                rotation=wing_rotation,
            )
        )
    return wings


def beak_parts(pose: Pose) -> list[Part]:
    """Return the beak: one closed ellipsoid, or an upper and a lower half around the mouth.

    Returns:
        The beak parts.

    """
    beak_center = np.array([
        0,
        squashed_y(HEAD_CENTER[1] + pose.head_offset_y - 1.5, squash=pose.squash),
        HEAD_CENTER[2] + 5.9,
    ])
    if not pose.beak_open:
        return [
            make_part('beak', center=beak_center, radii=(1.1, 1.2, 1.3), material=material_beak)
        ]
    return [
        make_part(
            'mouth',
            center=beak_center + np.array([0, -1.0, -0.2]),
            radii=(0.9, 0.9, 1.0),
            material=material_mouth,
        ),
        make_part(
            'beak',
            center=beak_center + np.array([0, 0.5, 0.1]),
            radii=(1.1, 0.7, 1.2),
            material=material_beak,
        ),
        make_part(
            'beak',
            center=beak_center + np.array([0, -1.7, 0.0]),
            radii=(0.9, 0.6, 1.0),
            material=material_beak,
        ),
    ]


class HatStar(BaseModel):
    """A star on the hat: where it sits, which way it faces, and whether it is the big kind."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    position: FloatArray
    normal: FloatArray
    big: bool


def hat_parts(pose: Pose) -> tuple[list[Part], list[HatStar]]:
    """Return the hat (brim, band, a curve of balls, the pompon) and its stars.

    Returns:
        The hat parts and the stars on them.

    """
    squash = pose.squash
    hat_group = rotation_z(radians_of(-pose.hat_roll)) @ rotation_x(radians_of(pose.hat_pitch))
    hat_base = np.array([
        0,
        squashed_y(8.6 + pose.head_offset_y, squash=squash) + pose.hat_lift,
        0.5,
    ])

    def hat_point(local: Vector) -> FloatArray:
        return hat_base + hat_group @ np.array(local)

    hat = [
        make_part(
            'brim',
            center=hat_point((0, 0, 0)),
            radii=(9.6, 1.3 * (BRIM_SQUASH_SHARE + squash / 2), 9.2),
            material=material_brim,
            rotation=hat_group @ rotation_x(radians_of(7)),
        ),
        make_part(
            'band',
            center=hat_point((0, 1.9, 0)),
            radii=(7.5, 0.9, 7.2),
            material=material_gold,
            rotation=hat_group @ rotation_x(radians_of(6)),
        ),
    ]
    hat_balls: list[tuple[tuple[float, float, float], float]] = []
    for index in range(HAT_BALL_COUNT):
        fraction = index / (HAT_BALL_COUNT - 1)
        lateral = (6.2 + pose.tip_swing) * fraction**2.2
        back = -pose.tip_back * fraction**2.2
        up = (
            1.0 + pose.hat_height * fraction - pose.tip_droop * pose.hat_height * 0.55 * fraction**2
        )
        radius = max(1.0, 6.6 * (1 - fraction) ** 1.1 + 0.5)
        local = (lateral, up, back)
        hat_balls.append((local, radius))
        hat.append(
            make_part(
                'hat',
                center=hat_point(local),
                radii=(radius, radius, radius),
                material=material_hat,
            )
        )
    tip_local, _ = hat_balls[-1]
    hat.append(
        make_part(
            'pompon',
            center=hat_point((tip_local[0], tip_local[1] + 0.3, tip_local[2])),
            radii=(1.5, 1.5, 1.5),
            material=material_gold,
        )
    )
    stars: list[HatStar] = []
    for index, direction in HAT_STAR_SITES:
        local, radius = hat_balls[index]
        unit = np.array(direction) / np.linalg.norm(direction)
        stars.append(
            HatStar(
                position=hat_base + hat_group @ (np.array(local) + unit * radius),
                normal=hat_group @ unit,
                big=index in BIG_STAR_BALLS,
            )
        )
    return hat, stars


def build_parts(pose: Pose) -> tuple[list[Part], list[HatStar], tuple[float, float, float]]:
    """Return every part of the owl in the pose, its hat stars, and the head center.

    The order of the parts is the order the renderer breaks depth ties in, so it stays fixed.

    Returns:
        The parts, the hat stars and the head center.

    """
    body_and_head_and_tail, head_center = body_parts(pose)
    body, head, tail = body_and_head_and_tail
    hat, stars = hat_parts(pose)
    parts = [body, head, tail, *foot_parts(pose), *wing_parts(pose), *beak_parts(pose), *hat]
    return parts, stars, head_center


# ---- overlay art (drawn after the outline) ----
SPARK: Final = ('.Y.', 'YGY', '.Y.')
SPARK_BIG: Final = ('..Y..', '..Y..', 'GYYYG', '..Y..', '..G..')
DOT_GOLD: Final = ('Y',)
HEART: Final = ('.p.p.', 'pPppp', 'ppppp', '.ppq.', '..q..')
HEART_SMALL: Final = ('p.p', 'ppp', '.p.')
QUESTION: Final = ('.C.', 'C.C', '..C', '.C.', '...', '.C.')
EXCLAIM: Final = ('YY', 'YG', 'YG', '..', 'YG')
HASH: Final = ('X.X', 'XXX', 'X.X', 'XXX', 'X.X')
PERCENT: Final = ('C.C', '..C', '.C.', 'C..', 'C.C')
CROSS: Final = ('X.X', '.X.', 'X.X')
Z_SMALL: Final = ('CCC', '.C.', 'CCC')
Z_BIG: Final = ('CCCC', '..C.', '.C..', 'CCCC')
PUFF: Final = ('.Z.', 'ZZZ', '.Z.')
PUFF_BIG: Final = ('.ZZ.', 'ZZZZ', 'ZZZZ', '.ZZ.')
TEAR: Final = ('t', 'T')
BULB: Final = (
    '..yyy..',
    '.yYYYy.',
    'yYYYYYy',
    'yYYYYYy',
    '.yYYYy.',
    '..yYy..',
    '..zZz..',
    '..zzz..',
)
