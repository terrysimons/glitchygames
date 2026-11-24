"""Cantrip's parts, palette and renderer.

Cantrip is a small owlet in an oversized crimson wizard hat.  Every body part is an ellipsoid, ray-cast
orthographically from a three-quarter top-down camera with a z-buffer, so all eight directions come from one
3D model turned by the facing angle: the west directions are lit from the upper left rather than mirrored, and
the back views show the real back (tail, scalloped shoulders, the hat's back star).  Eyes, beak, blush and hat
stars are features placed on 3D surface points, so they sit correctly (and vanish when turned away).

Run with: uv run --with numpy --with pydantic python build.py
"""

import math

import numpy as np
from pydantic import BaseModel, ConfigDict

KEY = '@'
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Azimuth of the facing direction: 0 faces the viewer, 90 faces screen-right, 180 faces away.
THETA = {'s': 0, 'se': 45, 'e': 90, 'ne': 135, 'n': 180, 'nw': -135, 'w': -90, 'sw': -45}

PALETTE = {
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
}
SOFT = set('s')

ORIGIN_ROW = 21.7  # screen row of the body-local origin (head and body join)
TILT = 0.30  # camera pitch, radians (three-quarter top-down)
GROUND = -7.6  # body-local y of the soles, anchor for squash
LIGHT = np.array([-0.5, 0.65, 0.58])
LIGHT = LIGHT / np.linalg.norm(LIGHT)
VIEW = np.array([0.0, math.sin(TILT), math.cos(TILT)])
HEAD_CENTER = (0.0, 3.0, 0.3)
HEAD_RADII = (7.0, 5.0, 6.0)


def rot_x(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_z(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def rad(degrees):
    return math.radians(degrees)


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str = 's'
    body_dx: float = 0.0
    body_dy: float = 0.0  # lift in pixels (flight, hops)
    squash: float = 1.0  # vertical scale anchored at the soles
    head_dy: float = 0.0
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
    feet: str = 'stand'  # stand, tuck, dangle
    tail_lift: float = 20.0
    tail_yaw: float = 0.0
    shadow: float = 1.0
    eyes: str = 'normal'  # normal closed happy heart cross dizzy wide sparkle
    openness: float = 1.0
    lid_slant: float = 0.0  # positive angry, negative sad
    look_dx: int = 0
    look_dy: int = 0
    beak_open: int = 0
    blush: int = 0
    stars: int = 1  # hat star twinkle phase 0..2
    tip_glow: int = 0
    hat_height: float = 9.0


class Part:
    def __init__(self, key, center, radii, material, rotation=None):
        self.key = key
        self.center = np.array(center, dtype=float)
        self.radii = np.array(radii, dtype=float)
        self.material = material
        self.rotation = np.eye(3) if rotation is None else rotation


def ramp(chars, level):
    return np.array(list(chars))[level]


def shade_level(lambert):
    return np.digitize(lambert, [0.0, 0.38, 0.72])


# ---- materials: each takes (owl-local point, owl-local normal, unit-sphere coords, level) -> glyph array ----
def feather_scallops(point, offset=0.0):
    row = np.floor((point[:, 1] + offset) / 2.4)
    column = (point[:, 0] + (row % 2) * 1.5 + 100) % 3.0
    return (column < 1.1) & (((point[:, 1] + offset) % 2.4) < 1.2)


def material_body(point, normal, unit, level):
    belly = (normal[:, 2] > 0.05) & (np.abs(normal[:, 0]) < 0.78)
    out = ramp('bBBu', level)
    cream = ramp('mMnN', level)
    chevron = feather_scallops(point) & (normal[:, 1] < 0.55)
    belly_glyph = np.where(chevron, ramp('bBBu', level), cream)
    back_spot = feather_scallops(point, 1.2) & (normal[:, 2] < -0.05)
    back_glyph = np.where(back_spot, ramp('uUMM', level), out)
    return np.where(belly, belly_glyph, back_glyph)


def material_head(point, normal, unit, level):
    forward = normal[:, 0] * 0 + normal[:, 2] - 0.05 * normal[:, 1]
    disc = forward > 0.5
    rim = (forward > 0.4) & ~disc
    glyph = ramp('bBBu', level)
    glyph = np.where(rim, ramp('BBuu', level), glyph)
    return np.where(disc, ramp('mMnN', level), glyph)


def material_wing(side):
    def material(point, normal, unit, level):
        outward = unit[:, 0] * side
        tip = outward > -0.1
        bar = (np.floor((unit[:, 2] + 1.0) * 2.6) % 2) == 0
        base = ramp('bbbB', level)
        return np.where(tip, np.where(bar, ramp('BuUU', level), ramp('uUMM', level)), base)

    return material


def material_tail(point, normal, unit, level):
    bar = (np.floor((unit[:, 2] + 1.0) * 2.0) % 2) == 0
    return np.where(bar, ramp('bBBu', level), ramp('uUMM', level))


def material_hat(point, normal, unit, level):
    return ramp('rRxX', level)


def material_brim(point, normal, unit, level):
    rim = np.abs(unit[:, 1]) > 0.55
    return np.where(rim, ramp('rRRx', level), ramp('RxxX', level))


def material_gold(point, normal, unit, level):
    return ramp('gGyY', level)


def material_beak(point, normal, unit, level):
    return ramp('eEEF', level)


def material_mouth(point, normal, unit, level):
    return ramp('kkoo', level)


def material_foot(point, normal, unit, level):
    return ramp('eEEF', level)


def build_parts(pose):
    squash = pose.squash

    def sy(y):
        return GROUND + (y - GROUND) * squash

    parts = []
    parts.append(Part('body', (0, sy(-2.6), 0), (6.6, 5.2 * squash, 5.9), material_body))
    head_center = (0, sy(HEAD_CENTER[1] + pose.head_dy), HEAD_CENTER[2])
    parts.append(
        Part(
            'head',
            head_center,
            (HEAD_RADII[0], HEAD_RADII[1] * squash, HEAD_RADII[2]),
            material_head,
        )
    )
    # tail
    tail_rotation = rot_y(rad(pose.tail_yaw)) @ rot_x(rad(pose.tail_lift))
    tail_center = np.array([0, sy(-4.0), -6.2]) + np.array([pose.tail_yaw * 0.12, 0, 0])
    parts.append(Part('tail', tail_center, (3.3, 1.0, 4.8), material_tail, tail_rotation))
    # feet
    foot_y = -6.9
    for side, lift, forward in (
        (-1, pose.left_foot_lift, pose.left_foot_forward),
        (1, pose.right_foot_lift, pose.right_foot_forward),
    ):
        if pose.feet == 'stand':
            center = (side * 2.7, sy(foot_y) + lift, 2.4 + forward)
            radii = (1.7, 1.0, 2.1)
        elif pose.feet == 'tuck':
            center = (side * 2.5, sy(-6.5), 1.6)
            radii = (1.4, 0.8, 1.6)
        else:
            center = (side * 2.4, sy(-7.8) + lift, 1.4 + forward)
            radii = (1.0, 1.6, 1.0)
        parts.append(Part('foot', center, radii, material_foot))
    # wings
    shoulder_y = sy(0.7)
    for side in (-1, 1):
        angle = (
            pose.wing_angle if (side == 1 or pose.wing_left_angle is None) else pose.wing_left_angle
        )
        wing_rotation = (
            rot_y(side * rad(pose.wing_sweep))
            @ rot_z(side * rad(angle))
            @ rot_x(rad(pose.wing_roll))
        )
        direction = wing_rotation @ np.array([side, 0.0, 0.0])
        length = pose.wing_length
        shoulder = np.array([side * 5.7, shoulder_y, -1.2])
        center = shoulder + direction * length * 0.92
        parts.append(
            Part(
                'wing_right' if side == 1 else 'wing_left',
                center,
                (length, pose.wing_thickness, pose.wing_chord),
                material_wing(side),
                wing_rotation,
            )
        )
    # beak
    beak_center = np.array([0, sy(HEAD_CENTER[1] + pose.head_dy - 1.5), HEAD_CENTER[2] + 5.9])
    if pose.beak_open:
        parts.append(
            Part('mouth', beak_center + np.array([0, -1.0, -0.2]), (0.9, 0.9, 1.0), material_mouth)
        )
        parts.append(
            Part('beak', beak_center + np.array([0, 0.5, 0.1]), (1.1, 0.7, 1.2), material_beak)
        )
        parts.append(
            Part('beak', beak_center + np.array([0, -1.7, 0.0]), (0.9, 0.6, 1.0), material_beak)
        )
    else:
        parts.append(Part('beak', beak_center, (1.1, 1.2, 1.3), material_beak))
    # hat
    hat_group = rot_z(rad(-pose.hat_roll)) @ rot_x(rad(pose.hat_pitch))
    hat_base = np.array([0, sy(8.6 + pose.head_dy) + pose.hat_lift, 0.5])

    def hat_point(local):
        return hat_base + hat_group @ np.array(local)

    parts.append(
        Part(
            'brim',
            hat_point((0, 0, 0)),
            (9.6, 1.3 * (0.5 + squash / 2), 9.2),
            material_brim,
            hat_group @ rot_x(rad(7)),
        )
    )
    parts.append(
        Part(
            'band',
            hat_point((0, 1.9, 0)),
            (7.5, 0.9, 7.2),
            material_gold,
            hat_group @ rot_x(rad(6)),
        )
    )
    count = 14
    height = pose.hat_height
    hat_balls = []
    for index in range(count):
        t = index / (count - 1)
        lateral = (6.2 + pose.tip_swing) * t**2.2
        back = -pose.tip_back * t**2.2
        up = 1.0 + height * t - pose.tip_droop * height * 0.55 * t**2
        radius = max(1.0, 6.6 * (1 - t) ** 1.1 + 0.5)
        local = (lateral, up, back)
        hat_balls.append((local, radius))
        parts.append(Part('hat', hat_point(local), (radius, radius, radius), material_hat))
    tip_local, _ = hat_balls[-1]
    parts.append(
        Part(
            'pompon',
            hat_point((tip_local[0], tip_local[1] + 0.3, tip_local[2])),
            (1.5, 1.5, 1.5),
            material_gold,
        )
    )
    stars = []
    for index, direction in (
        (3, (0.0, 0.15, 1.0)),
        (5, (-0.9, 0.1, 0.45)),
        (4, (0.9, 0.1, -0.5)),
        (2, (0.0, 0.2, -1.0)),
        (6, (0.4, 0.15, 1.0)),
    ):
        local, radius = hat_balls[index]
        unit = np.array(direction) / np.linalg.norm(direction)
        position = hat_base + hat_group @ (np.array(local) + unit * radius)
        stars.append((position, hat_group @ unit, 'big' if index in (3, 2) else 'small'))
    return parts, stars, head_center


class Renderer:
    def __init__(self, pose):
        self.pose = pose
        self.theta = rad(THETA[pose.direction])
        self.translation = np.array([pose.body_dx, pose.body_dy, 0.0])
        self.turn = rot_y(self.theta)

    def project(self, point):
        world = self.turn @ point + self.translation
        column = world[0] + 16.0
        row = -world[1] * math.cos(TILT) + world[2] * math.sin(TILT) + ORIGIN_ROW
        return column, row

    def facing(self, normal):
        return float((self.turn @ normal) @ VIEW)

    def cast(self, parts):
        columns, rows = np.meshgrid(np.arange(32), np.arange(32))
        screen_x = (columns.ravel() + 0.5) - 16.0
        screen_y = (rows.ravel() + 0.5) - ORIGIN_ROW
        origin = np.stack([screen_x, -screen_y * math.cos(TILT), screen_y * math.sin(TILT)], axis=1)
        depth = np.full(1024, -1e9)
        ident = np.full(1024, -1)
        world_normal = np.zeros((1024, 3))
        local_normal = np.zeros((1024, 3))
        local_point = np.zeros((1024, 3))
        unit_coords = np.zeros((1024, 3))
        for index, part in enumerate(parts):
            inverse_radii = 1.0 / part.radii
            matrix = np.diag(inverse_radii) @ part.rotation.T @ self.turn.T
            world_center = self.translation + self.turn @ part.center
            a = (origin - world_center) @ matrix.T
            b = matrix @ VIEW
            qa = b @ b
            qb = a @ b
            qc = (a * a).sum(axis=1) - 1.0
            disc = qb * qb - qa * qc
            hit = disc > 0
            s = np.where(hit, (-qb + np.sqrt(np.where(hit, disc, 0))) / qa, -1e9)
            win = hit & (s > depth)
            if not win.any():
                continue
            u = a + s[:, None] * b
            normal = (u * inverse_radii) @ (part.rotation.T @ self.turn.T)
            normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
            point = (origin + s[:, None] * VIEW - self.translation) @ self.turn
            depth[win] = s[win]
            ident[win] = index
            world_normal[win] = normal[win]
            local_normal[win] = normal[win] @ self.turn
            local_point[win] = point[win]
            unit_coords[win] = u[win]
        level = shade_level(world_normal @ LIGHT)
        glyphs = np.full(1024, KEY, dtype='U1')
        for index, part in enumerate(parts):
            mask = ident == index
            if mask.any():
                glyphs[mask] = part.material(
                    local_point[mask], local_normal[mask], unit_coords[mask], level[mask]
                )
        return glyphs.reshape(32, 32), ident.reshape(32, 32), level.reshape(32, 32)


def put(canvas, column, row, glyph):
    if 0 <= column < 32 and 0 <= row < 32:
        canvas[row][column] = glyph


def blit(canvas, art, column, row, behind=False):
    for dy, line in enumerate(art):
        for dx, char in enumerate(line):
            if char == '.':
                continue
            x, y = column + dx, row + dy
            if 0 <= x < 32 and 0 <= y < 32 and (not behind or canvas[y][x] == KEY):
                canvas[y][x] = char


def draw_eye(canvas, ident, parts, center, half_width, half_height, side, pose, style, allowed):
    column, row = center
    left = int(math.floor(column - half_width - 1))
    right = int(math.ceil(column + half_width + 1))
    top = int(math.floor(row - half_height - 1))
    bottom = int(math.ceil(row + half_height + 1))
    cx, cy = round(column - 0.5) + 0.5, round(row - 0.5) + 0.5
    inner = -1 if side > 0 else 1  # screen direction toward the other eye
    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            if not (0 <= x < 32 and 0 <= y < 32) or ident[y][x] not in allowed:
                continue
            dx, dy = x + 0.5 - cx, y + 0.5 - cy
            distance = (dx / half_width) ** 2 + (dy / half_height) ** 2
            glyph = None
            if style in ('normal', 'wide', 'sparkle', 'dizzy', 'cross') and distance <= 1.1:
                glyph = 'k' if distance > 0.55 else ('c' if dy < 0.6 else 'd')
                if style == 'cross':
                    glyph = 'k' if abs(abs(dx) - abs(dy)) < 0.8 else None
                elif style == 'dizzy':
                    glyph = 'k' if (distance > 0.5 or (abs(dx) < 0.6 and abs(dy) < 0.6)) else 'C'
                else:
                    pupil_x, pupil_y = dx - pose.look_dx, dy - pose.look_dy
                    if abs(pupil_x) < 0.6 and abs(pupil_y) < 0.6 and distance <= 0.75:
                        glyph = 'k'
                    if glyph == 'c' and dx < -0.2 and dy < -0.4 and distance < 0.7:
                        glyph = 'C'
                    if style == 'sparkle' and glyph in ('c', 'd') and dx > 0.4 and dy > 0.3:
                        glyph = 'C'
            elif style == 'closed' and abs(dy) < 0.6 and abs(dx) <= half_width:
                glyph = 'k'
            elif style == 'happy' and abs(dx) <= half_width:
                lift = round(-1.4 * (1 - (dx / half_width) ** 2))
                if y == round(cy - 0.5 + lift + 0.5):
                    glyph = 'k'
            elif style == 'heart':
                art = ('.p.p.', 'ppppp', 'ppppp', '.ppp.', '..p..')
                ax, ay = x - int(round(cx - 2.5)), y - int(round(cy - 2.5))
                if 0 <= ay < 5 and 0 <= ax < 5 and art[ay][ax] != '.':
                    glyph = 'P' if (ax, ay) == (1, 1) else ('q' if ay >= 3 else 'p')
            if glyph is None:
                continue
            if style in ('normal', 'wide', 'sparkle'):
                if (
                    pose.openness < 1.0
                    and dy < (1.0 - pose.openness) * 2 * half_height - half_height
                ):
                    glyph = 'B' if glyph != 'k' or distance < 0.9 else 'k'
                t = dx * inner
                if (
                    pose.lid_slant > 0
                    and dy < -half_height * 0.4 + pose.lid_slant * (t + half_width) * 0.5
                ):
                    glyph = 'B' if (glyph != 'k' or distance < 0.9) else 'k'
                if (
                    pose.lid_slant < 0
                    and dy < -half_height * 0.4 - pose.lid_slant * (t - half_width) * 0.5
                ):
                    glyph = 'B' if (glyph != 'k' or distance < 0.9) else 'k'
            canvas[y][x] = glyph


def render(pose):
    parts, stars, head_center = build_parts(pose)
    renderer = Renderer(pose)
    glyphs, ident, level = renderer.cast(parts)
    canvas = [list(row) for row in glyphs]
    keys = [part.key for part in parts]
    face_ids = {i for i, key in enumerate(keys) if key in ('head', 'beak', 'mouth')}
    hat_ids = {i for i, key in enumerate(keys) if key in ('hat',)}
    # shadow on the ground, drawn only where nothing else is
    if pose.shadow > 0:
        base_row = ORIGIN_ROW + 7.9
        radius_x = 8.0 * pose.shadow
        radius_y = 1.6 * pose.shadow
        for y in range(32):
            for x in range(32):
                if (
                    canvas[y][x] == KEY
                    and ((x + 0.5 - 16 - pose.body_dx) / radius_x) ** 2
                    + ((y + 0.5 - base_row) / radius_y) ** 2
                    <= 1.0
                ):
                    canvas[y][x] = 's'
    # hat stars
    for position, normal, size in stars:
        if renderer.facing(normal) < 0.25:
            continue
        column, row = renderer.project(position)
        cx, cy = int(math.floor(column)), int(math.floor(row))
        if 0 <= cx < 32 and 0 <= cy < 32 and ident[cy][cx] in hat_ids:
            if size == 'big' and pose.stars != 1:
                art = ['.Y.', 'YyY', '.Y.']
                blit(canvas, art, cx - 1, cy - 1)
            elif size == 'big':
                art = ['.y.', 'yYy', '.y.']
                blit(canvas, art, cx - 1, cy - 1)
            else:
                put(canvas, cx, cy, 'Y' if pose.stars == 2 else 'y')
    # eyes
    eye_row_offset = -0.1
    for side in (-1, 1):
        azimuth = side * rad(32)
        elevation = rad(eye_row_offset * 10)
        unit = np.array([
            math.sin(azimuth) * math.cos(elevation),
            math.sin(elevation),
            math.cos(azimuth) * math.cos(elevation),
        ])
        point = np.array(head_center) + unit * np.array(HEAD_RADII) * np.array([1, pose.squash, 1])
        normal = unit / np.array(HEAD_RADII)
        normal /= np.linalg.norm(normal)
        facing = renderer.facing(normal)
        if facing < 0.24:
            continue
        column, row = renderer.project(point)
        half_width = 2.6 * max(0.5, facing**0.6)
        half_height = 2.6 * (0.6 + 0.4 * pose.squash) if pose.eyes != 'wide' else 3.0
        if pose.eyes == 'wide':
            half_width = 3.0 * max(0.5, facing**0.6)
        style = pose.eyes
        if pose.openness <= 0.08 and style in ('normal', 'wide', 'sparkle'):
            style = 'closed'
        screen_side = 1 if column > 16 + pose.body_dx else -1
        draw_eye(
            canvas,
            ident,
            parts,
            (column, row),
            half_width,
            half_height,
            screen_side,
            pose,
            style,
            face_ids,
        )
        if pose.blush:
            blush_unit = np.array([
                math.sin(side * rad(56)) * 0.93,
                -0.38,
                math.cos(side * rad(56)) * 0.93,
            ])
            blush_point = np.array(head_center) + blush_unit * np.array(HEAD_RADII)
            blush_normal = blush_unit / np.array(HEAD_RADII)
            blush_normal /= np.linalg.norm(blush_normal)
            if renderer.facing(blush_normal) > 0.3:
                bc, br = renderer.project(blush_point)
                for dx in (0, 1):
                    put(
                        canvas,
                        int(math.floor(bc)) + dx - 1,
                        int(math.floor(br)),
                        'p' if pose.blush > 1 else 'X',
                    )
    # outline
    result = [row[:] for row in canvas]
    for y in range(32):
        for x in range(32):
            if canvas[y][x] == KEY:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < 32 and 0 <= ny < 32 and canvas[ny][nx] not in (KEY, 's'):
                        result[y][x] = 'o'
                        break
    return result


def rows_of(canvas):
    return [''.join(row) for row in canvas]


# ---- overlay art (drawn after the outline) ----
SPARK = ('.Y.', 'YGY', '.Y.')
SPARK_BIG = ('..Y..', '..Y..', 'GYYYG', '..Y..', '..G..')
DOT_GOLD = ('Y',)
HEART = ('.p.p.', 'pPppp', 'ppppp', '.ppq.', '..q..')
HEART_SMALL = ('p.p', 'ppp', '.p.')
QUESTION = ('.C.', 'C.C', '..C', '.C.', '...', '.C.')
EXCLAIM = ('YY', 'YG', 'YG', '..', 'YG')
HASH = ('X.X', 'XXX', 'X.X', 'XXX', 'X.X')
PERCENT = ('C.C', '..C', '.C.', 'C..', 'C.C')
CROSS = ('X.X', '.X.', 'X.X')
Z_SMALL = ('CCC', '.C.', 'CCC')
Z_BIG = ('CCCC', '..C.', '.C..', 'CCCC')
PUFF = ('.Z.', 'ZZZ', '.Z.')
PUFF_BIG = ('.ZZ.', 'ZZZZ', 'ZZZZ', '.ZZ.')
TEAR = ('t', 'T')
BULB = ('..yyy..', '.yYYYy.', 'yYYYYYy', 'yYYYYYy', '.yYYYy.', '..yYy..', '..zZz..', '..zzz..')
