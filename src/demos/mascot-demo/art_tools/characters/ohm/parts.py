"""Ohm's parts, palette and renderer.

Ohm is drawn from a lit ellipsoid: every body pixel gets a sphere normal, and the face disc, eyes, beak,
folded wings, resistor bands and light all come from that normal.  That keeps all eight directions
consistent (and the west directions lit from the upper left rather than mirrored) without hand-drawing
eight bodies.  The Omega halo is a billboard: it is the same in every direction, so it never mirrors.
"""

import math

from pydantic import BaseModel, ConfigDict

KEY = '@'
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Azimuth of the facing direction: 0 faces the viewer, 90 faces screen-right, 180 faces away.
THETA = {'s': 0, 'se': 45, 'e': 90, 'ne': 135, 'n': 180, 'nw': -135, 'w': -90, 'sw': -45}

PALETTE = {
    KEY: (255, 0, 255, 255),
    'o': (0x3B, 0x20, 0x15, 255),  # outline
    'q': (0xA3, 0x77, 0x4A, 255),
    'Q': (0xC9, 0x9B, 0x65, 255),  # sand ramp, dark to light
    'h': (0xE6, 0xC5, 0x8C, 255),
    'H': (0xF7, 0xE3, 0xB4, 255),
    't': (0x5C, 0x2A, 0x1A, 255),
    'T': (0x8E, 0x44, 0x29, 255),  # terracotta ramp
    'r': (0xB8, 0x61, 0x3E, 255),
    'R': (0xDB, 0x84, 0x60, 255),
    'g': (0x8F, 0x64, 0x14, 255),
    'G': (0xC9, 0x95, 0x24, 255),  # gold ramp (halo)
    'y': (0xF5, 0xC8, 0x4A, 255),
    'Y': (0xFF, 0xEF, 0xA8, 255),
    'n': (0x6B, 0x3F, 0x22, 255),
    'k': (0x1E, 0x16, 0x12, 255),  # resistor bands: brown, black
    'x': (0xC0, 0x3A, 0x2B, 255),  # resistor band: red
    'w': (0x8A, 0x90, 0x99, 255),
    'W': (0xD3, 0xD8, 0xDC, 255),  # wire leads
    'c': (0x4F, 0xE3, 0xFF, 255),
    'C': (0xD6, 0xFC, 0xFF, 255),  # Lucid cyan, hot core
    'd': (0x18, 0x6E, 0x8C, 255),
    'e': (0x2F, 0xA9, 0xCC, 255),  # dim and mid cyan
    'b': (0xF0, 0xA0, 0x30, 255),
    'B': (0xB0, 0x66, 0x1C, 255),  # beak
    's': (0x2A, 0x1A, 0x12, 110),  # ground shadow
    'a': (0xF5, 0xC8, 0x4A, 85),
    'A': (0xFF, 0xE0, 0x80, 150),  # halo glow (soft)
    # extensions used by the emote modules
    '8': (0xFF, 0x6F, 0xA8, 255),
    '9': (0xB8, 0x2E, 0x68, 255),
    'f': (0xFF, 0xC2, 0xDA, 255),
    'j': (0xE0, 0x4A, 0x2A, 255),
    'J': (0x8C, 0x1E, 0x14, 255),
    'l': (0xFF, 0xD8, 0x5C, 255),
    'L': (0xFF, 0xFB, 0xD0, 255),
    'm': (0x7F, 0xD0, 0xFF, 255),
    'M': (0x3A, 0x8F, 0xD0, 255),
}
SOFT = set('saA')

BODY_CENTER_X = 16.0
BODY_CENTER_Y = 17.6
BODY_RADIUS_X = 9.8
BODY_RADIUS_Y = 8.3
LIGHT = (-0.5, -0.62, 0.6)
LIGHT_LENGTH = math.sqrt(sum(component * component for component in LIGHT))
LIGHT = tuple(component / LIGHT_LENGTH for component in LIGHT)

SAND = 'qQhH'
TERRACOTTA = 'tTrR'
BANDS = [
    (0.4, 2.0, 'n'),
    (3.2, 4.5, 'k'),
    (5.6, 7.0, 'x'),
]  # brown, black, red (gold is the headband)


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str = 's'
    body_dx: float = 0.0
    body_dy: float = 0.0
    squash: float = 1.0  # vertical scale of the body, anchored at the base
    halo_dx: float = 0.0
    halo_dy: float = 0.0
    halo_glow: int = 2  # 0 none .. 3 bright
    gem: int = 2  # apex gem brightness 0..3
    band_glow: int = 0  # 0 off, 1 gold, 2 bright
    wings: str = 'folded'  # folded or spread
    flap: float = 0.0  # +1 up-stroke, -1 down-stroke
    left_lift: int = 0
    right_lift: int = 0
    legs: str = 'stand'  # stand or dangle
    shadow: float = 1.0  # radius scale, 0 hides
    openness: float = 0.6  # eye opening: 0 closed .. 1 wide
    slant: float = 0.0  # lid slant: positive angry, negative sad
    eye_style: str = 'normal'  # normal, happy, closed, heart, spiral, cross
    look_dx: int = 0
    look_dy: int = 0
    beak_open: int = 0
    blush: int = 0
    band_lit: int = -1  # index of the one resistor band that glows (loading chase), -1 none
    halo_comet: float | None = (
        None  # degrees along the halo arc (-128 left foot .. +128 right foot)
    )
    gem_tint: str = 'cyan'  # cyan or red


def new_canvas():
    return [[KEY] * 32 for _ in range(32)]


def put(canvas, x, y, glyph):
    x = int(round(x))
    y = int(round(y))
    if 0 <= x < 32 and 0 <= y < 32:
        canvas[y][x] = glyph


def stamp(canvas, x, y, rows, legend):
    """Draw a small bitmap with its top-left at (x, y); '.' is skipped, others go through legend."""
    for row_index, row in enumerate(rows):
        for column_index, character in enumerate(row):
            if character != '.':
                put(canvas, x + column_index, y + row_index, legend.get(character, character))


def line(canvas, x0, y0, x1, y1, glyph):
    steps = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
    for step in range(steps + 1):
        fraction = step / steps
        put(canvas, x0 + (x1 - x0) * fraction, y0 + (y1 - y0) * fraction, glyph)


def fill_polygon(canvas, points, glyph_for):
    """Fill a convex-ish polygon; glyph_for(x, y) picks the glyph (or None to skip)."""
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    for y in range(max(0, int(min(ys))), min(32, int(max(ys)) + 1)):
        for x in range(max(0, int(min(xs))), min(32, int(max(xs)) + 1)):
            if point_in_polygon(x + 0.5, y + 0.5, points):
                glyph = glyph_for(x, y)
                if glyph:
                    canvas[y][x] = glyph


def point_in_polygon(px, py, points):
    inside = False
    count = len(points)
    for index in range(count):
        x0, y0 = points[index]
        x1, y1 = points[(index + 1) % count]
        if (y0 > py) != (y1 > py) and px < (x1 - x0) * (py - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def shade_level(lambert):
    if lambert < -0.05:
        return 0
    if lambert < 0.32:
        return 1
    if lambert < 0.64:
        return 2
    return 3


class Frame(BaseModel):
    """Geometry of the body for one pose; shared by every part."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float
    theta: float


def visual_theta(degrees):
    """Turn side views a little towards the viewer so the face stays readable in profile."""
    return degrees * 0.82 if abs(degrees) <= 90 else degrees


def frame_for(pose):
    squash = pose.squash
    radius_y = BODY_RADIUS_Y * squash
    base = BODY_CENTER_Y + BODY_RADIUS_Y + pose.body_dy
    return Frame(
        center_x=BODY_CENTER_X + pose.body_dx,
        center_y=base - radius_y,
        radius_x=BODY_RADIUS_X,
        radius_y=radius_y,
        theta=math.radians(visual_theta(THETA[pose.direction])),
    )


def sphere_point(frame, azimuth, elevation):
    """Screen position and depth of a point at the given azimuth/elevation (radians) on the body."""
    normal_x = math.cos(elevation) * math.sin(azimuth)
    normal_y = -math.sin(elevation)
    normal_z = math.cos(elevation) * math.cos(azimuth)
    return (
        frame.center_x + normal_x * frame.radius_x,
        frame.center_y + normal_y * frame.radius_y,
        normal_z,
    )


def draw_shadow(canvas, pose, frame):
    if pose.shadow <= 0:
        return
    radius_x = 9.0 * pose.shadow
    radius_y = 1.5 * pose.shadow
    for y in range(32):
        for x in range(32):
            if ((x + 0.5 - 16 - pose.body_dx) / radius_x) ** 2 + (
                (y + 0.5 - 29.6) / radius_y
            ) ** 2 <= 1:
                canvas[y][x] = 's'


def draw_halo(canvas, pose):
    """The Omega: a billboard arch with flared feet, a cyan gem at the apex, optional soft glow."""
    center_x = 16 + pose.halo_dx
    center_y = 5.9 + pose.halo_dy
    radius_x, radius_y = 5.6, 3.3
    gap = math.radians(52)
    ring = []
    for y in range(32):
        for x in range(32):
            delta_x = x + 0.5 - center_x
            delta_y = y + 0.5 - center_y
            radius = math.hypot(delta_x / radius_x, delta_y / radius_y)
            if not (0.72 < radius <= 1.0):
                continue
            if delta_y > 0 and math.atan2(abs(delta_x), delta_y) < gap:
                continue
            ring.append((x, y, delta_x, delta_y, radius))
    for x, y, delta_x, delta_y, radius in ring:
        lit = (-delta_x * 0.6 - delta_y * 0.8) / 4 + (1.0 - radius) * -0.5
        glyph = 'Y' if lit > 0.55 else 'y' if lit > 0.05 else 'G' if lit > -0.5 else 'g'
        canvas[y][x] = glyph
        if pose.halo_comet is not None:
            angle = math.degrees(math.atan2(delta_x, -delta_y))
            distance = pose.halo_comet - angle
            if abs(distance) < 13:
                canvas[y][x] = 'C'
            elif 13 <= distance < 34:
                canvas[y][x] = 'Y'
    end_x = radius_x * math.sin(gap)
    end_y = center_y + radius_y * math.cos(gap)
    for side in (-1, 1):
        for step in range(4):
            x = center_x + side * (end_x + step - 0.4)
            canvas[int(end_y)][int(x)] = 'y' if step < 3 else 'G'
            canvas[int(end_y) + 1][int(x)] = 'G' if step < 3 else 'g'
    gem_glyphs = (
        {0: 'd', 1: 'e', 2: 'c', 3: 'C'}
        if pose.gem_tint == 'cyan'
        else {0: 'J', 1: 'J', 2: 'j', 3: 'L'}
    )
    apex_x = int(center_x)
    apex_y = int(center_y - radius_y + 0.2)
    for offset in (-1, 0):
        canvas[apex_y][apex_x + offset] = gem_glyphs[pose.gem]
        canvas[apex_y + 1][apex_x + offset] = gem_glyphs[max(pose.gem - 1, 0)]
    interior = {
        (x, y)
        for y in range(32)
        for x in range(32)
        if math.hypot((x + 0.5 - center_x) / radius_x, (y + 0.5 - center_y) / radius_y) <= 0.72
        and y + 0.5 < end_y + 1
    }
    return ring, interior


def draw_tail(canvas, pose, frame):
    """A short terracotta fan behind the body, only visible when the owl faces away."""
    center_x = frame.center_x - math.sin(frame.theta) * 6.5
    top = frame.center_y + frame.radius_y - 3 + (1 if math.cos(frame.theta) < 0 else -1)
    for row in range(4):
        half = 2.8 + row * 0.5
        for x in range(32):
            if abs(x + 0.5 - center_x) <= half:
                glyph = 'T' if row < 3 else 't'
                if abs(x + 0.5 - center_x) < 0.6 and row > 0:
                    glyph = 'r'
                put(canvas, x, top + row, glyph)


def draw_legs(canvas, pose, frame):
    theta = frame.theta
    spread = 1.4 + 2.2 * abs(math.cos(theta))
    bottom = frame.center_y + frame.radius_y
    for side, lift in ((-1, pose.left_lift), (1, pose.right_lift)):
        leg_x = frame.center_x + side * spread
        leg_y_shift = -side * math.sin(theta) * 0.9
        if pose.legs == 'dangle':
            foot_y = bottom + 2.2 - lift
        else:
            foot_y = 28.6 + leg_y_shift - lift
        for y in range(int(bottom - 2), int(foot_y) + 1):
            put(canvas, leg_x, y, 'w' if y % 2 == 0 else 'W')
        direction = 1 if math.sin(theta) > 0.3 else -1 if math.sin(theta) < -0.3 else side
        if math.cos(theta) < -0.3 and abs(math.sin(theta)) < 0.3:
            direction = side
        put(canvas, leg_x + direction, foot_y, 'y')
        put(canvas, leg_x + 2 * direction, foot_y, 'G')
        put(canvas, leg_x, foot_y, 'y')


def body_pixel(pose, frame, x, y):
    """Glyph for one body pixel, or None outside the pebble."""
    normal_x = (x + 0.5 - frame.center_x) / frame.radius_x
    normal_y = (y + 0.5 - frame.center_y) / frame.radius_y
    # a flattened-base pebble: superellipse mask, ellipsoid normals
    if abs(normal_x) ** 2.5 + abs(normal_y) ** 2.5 > 1.0:
        return None
    squared = normal_x * normal_x + normal_y * normal_y
    normal_z = math.sqrt(max(0.03, 1 - squared))
    length = math.sqrt(squared + normal_z * normal_z)
    normal_x, normal_y, normal_z = normal_x / length, normal_y / length, normal_z / length
    theta = frame.theta
    facing = (math.sin(theta), 0.2, math.cos(theta))
    facing_length = math.sqrt(sum(component * component for component in facing))
    in_front = (normal_x * facing[0] + normal_y * facing[1] + normal_z * facing[2]) / facing_length
    lambert = normal_x * LIGHT[0] + normal_y * LIGHT[1] + normal_z * LIGHT[2]
    level = shade_level(lambert)
    crown = normal_y < -0.62
    sand = not crown
    ramp = SAND if sand else TERRACOTTA
    glyph = ramp[level]
    if sand and level >= 2 and (x + 2 * y) % 4 == 0 and in_front < 0.85:
        glyph = ramp[level - 1]  # feather scallop texture
    if crown and level >= 2 and (x + 2 * y) % 4 == 0:
        glyph = ramp[level - 1]
    # resistor bands wrap the body: height measured on the ring, so they curve
    if -0.67 <= normal_y < -0.56:  # the gold tolerance band, as a headband at the crown's edge
        glyph = 'y' if level >= 2 else 'G'
        if pose.band_glow:
            glyph = 'Y'
    band_v = (y + 0.5 - frame.center_y) - 1.8 * normal_z
    for band_index, (low, high, band_glyph) in enumerate(BANDS):
        if low <= band_v < high and normal_y > -0.2:
            glyph = band_glyph
            if pose.band_lit == band_index:
                glyph = 'Y'
            elif pose.band_glow:
                glyph = 'G' if band_glyph == 'k' else 'Y' if pose.band_glow > 1 else 'y'
    return glyph, normal_x, normal_y, normal_z, level


def draw_body(canvas, pose, frame):
    for y in range(32):
        for x in range(32):
            result = body_pixel(pose, frame, x, y)
            if result:
                canvas[y][x] = result[0]


def draw_wings_folded(canvas, pose, frame):
    theta = frame.theta
    for side in (-1, 1):
        wing_azimuth = theta + side * math.radians(80 + 45 * max(0.0, -math.cos(theta)))
        for y in range(32):
            for x in range(32):
                result = body_pixel(pose, frame, x, y)
                if not result:
                    continue
                _, normal_x, normal_y, normal_z, level = result
                if normal_z < 0.02:
                    continue
                azimuth = math.atan2(normal_x, normal_z)
                elevation = math.asin(max(-1, min(1, -normal_y)))
                delta = (azimuth - wing_azimuth + math.pi) % (2 * math.pi) - math.pi
                oval = (delta / math.radians(27)) ** 2 + ((elevation + 0.2) / 0.62) ** 2
                if oval < 1.0:
                    glyph = TERRACOTTA[min(3, max(0, level))]
                    if elevation < -0.35 and (x + y) % 2 == 0:
                        glyph = TERRACOTTA[max(0, level - 1)]  # feather tips
                    if oval > 0.72:
                        glyph = TERRACOTTA[max(0, level - 1)]
                    canvas[y][x] = glyph


def eye_positions(frame):
    theta = frame.theta
    positions = []
    for side in (-1, 1):
        azimuth = theta + side * math.radians(27)
        x, y, depth = sphere_point(frame, azimuth, math.radians(28))
        positions.append((x, y, depth, side))
    return positions


def draw_face(canvas, pose, frame):
    theta = frame.theta
    elevation_face = math.radians(34)
    face_x = math.cos(elevation_face) * math.sin(theta)
    face_y = -math.sin(elevation_face)
    face_z = math.cos(elevation_face) * math.cos(theta)
    threshold = math.cos(math.radians(38))
    for y in range(32):
        for x in range(32):
            result = body_pixel(pose, frame, x, y)
            if not result:
                continue
            _, normal_x, normal_y, normal_z, level = result
            if normal_z < 0.02:
                continue
            if normal_x * face_x + normal_y * face_y + normal_z * face_z > threshold:
                ring_value = normal_x * face_x + normal_y * face_y + normal_z * face_z
                glyph = SAND[min(3, level + 1)] if level >= 1 else SAND[1]
                if ring_value < threshold + 0.05:
                    glyph = 'T' if level < 2 else 'r'  # terracotta rim of the facial disc
                canvas[y][x] = glyph
    face_center = sphere_point(frame, theta, elevation_face)
    for ex, ey, depth, side in eye_positions(frame):
        if depth > 0.12:
            draw_eye(canvas, pose, ex, ey, depth, face_center[0], side)
    draw_beak(canvas, pose, frame)
    if pose.blush:
        for ex, ey, depth, side in eye_positions(frame):
            if depth > 0.3:
                for dx in (-1, 0, 1):
                    put(canvas, ex + dx, ey + 3.4, '8' if dx < 1 else 'f')


def draw_eye(canvas, pose, center_x, center_y, depth, face_center_x, side):
    half_width = 2.7 * (0.3 + 0.7 * depth)
    half_height = 2.6
    style = pose.eye_style
    inner_sign = 1 if face_center_x > center_x else -1
    if abs(face_center_x - center_x) < 0.4:
        inner_sign = -side
    first_x = int(center_x - half_width - 0.5)
    last_x = int(center_x + half_width + 0.5)
    for y in range(int(center_y - half_height - 1), int(center_y + half_height + 2)):
        for x in range(first_x, last_x + 1):
            normal_x = (x + 0.5 - center_x) / (half_width + 0.3)
            normal_y = (y + 0.5 - center_y) / half_height
            distance = normal_x * normal_x + normal_y * normal_y
            if distance > 1.05:
                continue
            glyph = eye_pixel(
                pose, style, x, y, center_x, center_y, half_width, half_height, distance, inner_sign
            )
            if glyph:
                canvas[y][x] = glyph


def eye_pixel(pose, style, x, y, center_x, center_y, half_width, half_height, distance, inner_sign):
    relative_x = x + 0.5 - center_x
    relative_y = y + 0.5 - center_y
    if style in ('closed', 'happy'):
        if style == 'closed':
            return 'o' if abs(relative_y - 0.8) < 0.6 else None
        arch = -abs(relative_x) * 0.9 + 0.9  # a ^ shape
        return (
            'o'
            if abs(relative_y - arch + 0.3) < 0.55 and abs(relative_x) < half_width + 0.5
            else None
        )
    if style == 'heart':
        rows = [' 8 8 ', '88888', ' 888 ', '  8  ']
        column = int(round(relative_x + 2.0))
        row = int(round(relative_y + 1.5))
        if 0 <= row < 4 and 0 <= column < 5 and rows[row][column] == '8':
            return '8' if (row, column) != (0, 1) else 'f'
        return None
    if style == 'cross':
        return (
            'o'
            if abs(abs(relative_x) - abs(relative_y) * 0.8) < 0.7 and abs(relative_y) < 2
            else None
        )
    if style == 'spiral':
        angle = math.atan2(relative_y, relative_x)
        radius = math.hypot(relative_x, relative_y * 1.1)
        return (
            'c'
            if abs(((radius * 1.6 - angle / math.pi) % 2) - 1) < 0.5
            else 'o'
            if distance > 0.78
            else 'D' and 'd'
        )
    if distance > 0.72:
        return 'o'
    # lid: covers the eye above a line set by openness and slant
    lid_line = (
        center_y
        - half_height
        + 2 * half_height * (1 - pose.openness)
        + pose.slant * relative_x * inner_sign
    )
    if y + 0.5 < lid_line:
        return 'T' if y + 0.5 > lid_line - 1.2 else 'r'
    if y + 0.5 < lid_line + 0.9:
        return 'o'
    iris_x = relative_x - pose.look_dx * 0.6
    iris_y = relative_y - pose.look_dy * 0.6
    glyph = 'c' if iris_y < 0.9 else 'e'
    if iris_y > 1.6:
        glyph = 'd'
    if iris_x < -0.3 and relative_y < lid_line - center_y + 1.9 and glyph == 'c':
        glyph = 'C'
    return glyph


def draw_beak(canvas, pose, frame):
    theta = frame.theta
    x, y, depth = sphere_point(frame, theta, math.radians(4))
    if depth < -0.1:
        return
    side = math.sin(theta)
    if abs(side) < 0.55:
        rows = {
            0: ['bbb', 'bBb', ' B '],
            1: ['bbb', 'ooo', 'oBo'],
            2: ['bbb', 'ooo', 'ooo', 'oBo'],
        }[pose.beak_open]
        for row_index, row in enumerate(rows):
            for column_index, character in enumerate(row):
                if character != ' ':
                    put(canvas, x - 1.5 + column_index, y - 1.0 + row_index, character)
        return
    direction = 1 if side > 0 else -1
    rows = [(-1, 0, 'b'), (-1, 1, 'b'), (-1, 1, 'B')]
    shapes = ((2, 'b'), (3, 'b'), (2, 'B'))
    if pose.beak_open:
        shapes = ((2, 'b'), (2, 'o'), (3, 'B'))
    _ = rows
    for row_index, (length, glyph) in enumerate(shapes):
        for step in range(length):
            put(
                canvas,
                x
                + direction * (step - 1 + (1.0 if direction > 0 else 0.0) * 0)
                + direction * 0.5
                + (0.5 if direction > 0 else -0.5) * 0,
                y - 1.0 + row_index,
                glyph,
            )


def draw_wings_spread(canvas, pose, frame, near_pass):
    """Open wings for flight: a feather fan that swings about the shoulder.

    Seen from the front or back the wings reach out to the sides and swing up and down; seen from the side
    they trail behind and swing up and down.  Diagonals blend the two.  The flap angle is +1 at the top of
    the up-stroke (lit underside shows) and -1 at the bottom of the down-stroke.
    """
    theta = frame.theta
    angle = math.radians(12 + 46 * pose.flap)
    profile_weight = abs(math.sin(theta)) ** 1.0
    facing_sign = 1 if math.sin(theta) >= 0 else -1
    for side in (-1, 1):
        side_x = side * math.cos(theta)
        side_z = -side * math.sin(theta)
        if (side_z > 0.2) != near_pass:
            continue
        lateral = (side_x * math.cos(angle), -math.sin(angle))
        trailing = (-facing_sign * math.cos(angle), -math.sin(angle))
        direction_x = (1 - profile_weight) * lateral[0] + profile_weight * trailing[0]
        direction_y = (1 - profile_weight) * lateral[1] + profile_weight * trailing[1]
        length = math.hypot(direction_x, direction_y) or 1.0
        direction_x, direction_y = direction_x / length, direction_y / length
        normal_x, normal_y = -direction_y, direction_x
        if normal_y < 0:
            normal_x, normal_y = -normal_x, -normal_y  # the fan always opens downwards/backwards
        span = 5.4 + 3.1 * profile_weight
        shoulder_x = (
            frame.center_x
            + side_x * (frame.radius_x - 1.5)
            + math.sin(theta) * (-side_z) * 1.8
            - facing_sign * 3.0 * profile_weight
        )
        shoulder_y = frame.center_y - 2.5 + 1.8 * side_z
        underside = pose.flap > 0.5
        shades = ('h', 'Q', 'Q', 'q', 'q') if underside else ('R', 'r', 'r', 'T', 'T')
        far_dim = (
            {'R': 'r', 'r': 'T', 'T': 't', 'h': 'Q', 'Q': 'q', 'q': 'q'} if side_z < -0.2 else {}
        )
        corners = []
        target = canvas
        canvas = new_canvas()  # the wing is drawn on its own layer, then composited with an outline
        for feather in range(5):
            offset = feather - 2
            root = (shoulder_x + normal_x * offset * 0.8, shoulder_y + normal_y * offset * 0.8)
            tip_span = span * (1.0 - 0.1 * abs(offset)) + (
                0.0 if offset % 2 else 1.2
            )  # staggered feather tips
            tip = (
                shoulder_x + direction_x * tip_span + normal_x * offset * 1.7,
                shoulder_y + direction_y * tip_span + normal_y * offset * 1.7,
            )
            tip = (
                min(28.6, max(3.4, tip[0])),
                min(30.0, max(2.5, tip[1])),
            )  # keep a margin to the canvas edge
            corners.append((root, tip))

        def blend(first, second, fraction=0.6):
            return (
                first[0] + (second[0] - first[0]) * fraction,
                first[1] + (second[1] - first[1]) * fraction,
            )

        polygon = [corners[0][0], blend(*corners[0]), blend(*corners[4]), corners[4][0]]
        fill_polygon(canvas, polygon, lambda x, y: far_dim.get(shades[2], shades[2]))
        for feather, (root, tip) in enumerate(corners):
            glyph = far_dim.get(shades[feather], shades[feather])
            line(canvas, root[0], root[1], tip[0], tip[1], glyph)
            line(
                canvas,
                root[0] + normal_x * 0.9,
                root[1] + normal_y * 0.9,
                tip[0] + normal_x * 0.9,
                tip[1] + normal_y * 0.9,
                glyph,
            )
        # leading edge in gold, like the folded wing's shoulder
        leading_root, leading_tip = corners[0]
        line(
            canvas,
            leading_root[0],
            leading_root[1],
            leading_tip[0],
            leading_tip[1],
            'y' if not underside else 'H',
        )
        layer, canvas = canvas, target
        for y in range(32):
            for x in range(32):
                if layer[y][x] == KEY:
                    continue
                canvas[y][x] = layer[y][x]
        if near_pass:
            for y in range(32):
                for x in range(32):
                    if layer[y][x] != KEY or canvas[y][x] in SOFT or canvas[y][x] == KEY:
                        continue
                    if any(
                        0 <= x + dx < 32 and 0 <= y + dy < 32 and layer[y + dy][x + dx] != KEY
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    ):
                        canvas[y][x] = 'o'


def draw_wing_spread_pair(canvas, pose, frame, near_pass):
    draw_wings_spread(canvas, pose, frame, near_pass)


def draw_ohm(pose, extras=None):
    canvas = new_canvas()
    frame = frame_for(pose)
    draw_shadow(canvas, pose, frame)
    halo_ring = draw_halo(canvas, pose)
    draw_tail(canvas, pose, frame)
    draw_legs(canvas, pose, frame)
    spread = pose.wings == 'spread'
    if spread:
        draw_wing_spread_pair(canvas, pose, frame, near_pass=False)
    draw_body(canvas, pose, frame)
    if not spread:
        draw_wings_folded(canvas, pose, frame)
    draw_face(canvas, pose, frame)
    if spread:
        draw_wing_spread_pair(canvas, pose, frame, near_pass=True)
    if extras:
        extras(canvas, frame)
    return finish(canvas, pose, halo_ring)


def finish(canvas, pose, halo):
    halo_ring, halo_interior = halo
    solid = [
        [canvas[y][x] not in SOFT and canvas[y][x] != KEY for x in range(32)] for y in range(32)
    ]
    result = [row[:] for row in canvas]
    for y in range(32):
        for x in range(32):
            if solid[y][x]:
                continue
            for delta_x, delta_y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + delta_x, y + delta_y
                if 0 <= nx < 32 and 0 <= ny < 32 and solid[ny][nx]:
                    result[y][x] = 'o'
                    break
    if pose.halo_glow >= 2:
        glow = 'a' if pose.halo_glow < 3 else 'A'
        ring_cells = {(x, y) for x, y, *_ in halo_ring}
        for y in range(32):
            for x in range(32):
                if result[y][x] != KEY or (x, y) in halo_interior:
                    continue
                near = (
                    min(max(abs(x - ring_x), abs(y - ring_y)) for ring_x, ring_y in ring_cells) == 2
                )
                if near:
                    result[y][x] = glow
    return [''.join(row) for row in result]


# Small bitmaps for the emotes ('.' is transparent).
HEART = ['.f.8.', '88888', '.888.', '..9..']
SPARKLE = ['.y.', 'yCy', '.y.']
BANG = ['ll', 'lL', 'll', 'll', '..', 'll']
QUESTION = ['.cc.', 'c..c', '...c', '..c.', '.c..', '....', '.c..']
SMALL_Z = ['ccc', '.c.', 'ccc']
LARGE_Z = ['cccc', '..c.', '.c..', 'cccc']
VEIN = ['.j.j', 'jjjj', '.j.j', 'jjjj']
BULB_OFF = ['.www.', 'wWqqw', 'wqqqw', 'wqqqw', '.www.', '.WwW.', '..w..']
BULB_ON = ['.lll.', 'lLLLl', 'lLLLl', 'lLLLl', '.lll.', '.WwW.', '..w..']
PUFF = ['.HH.', 'HHHH', '.HH.']
TEAR = ['m', 'M']
