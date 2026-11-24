"""Qubit's parts, palette and renderer.

Qubit is a translucent, slender, egg-shaped owl in a superposition of two states, cyan and amber.  Every body
pixel is lit from a body ellipsoid (so the eight directions agree and the west views are lit from the upper
left instead of mirrored), then colored cyan or amber by an ordered dither against ``Pose.state`` (0 cyan,
1 amber, in between is a flicker).  The eyes always show the opposite state.  A faint ghost duplicate sits offset
beside the owl in the other state, and a small sphere orbits it, passing behind the body on its far side.
"""

import math

from pydantic import BaseModel, ConfigDict

KEY = '@'
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# Azimuth of the facing direction: 0 faces the viewer, 90 faces screen-right, 180 faces away.
THETA = {'s': 0, 'se': 45, 'e': 90, 'ne': 135, 'n': 180, 'nw': -135, 'w': -90, 'sw': -45}

PALETTE = {
    KEY: (255, 0, 255, 255),
    'o': (0x0A, 0x18, 0x3C, 235),  # outline, deep blue
    # cyan state body ramp, dark to hot (translucent)
    'a': (0x14, 0x6A, 0xA8, 215),
    'b': (0x2C, 0xA8, 0xE0, 205),
    'c': (0x6C, 0xDC, 0xFF, 200),
    'd': (0xCC, 0xF6, 0xFF, 205),
    # amber state body ramp, dark to hot (translucent)
    'e': (0xB0, 0x4A, 0x10, 215),
    'f': (0xF0, 0x8C, 0x1C, 205),
    'g': (0xFF, 0xBE, 0x48, 200),
    'h': (0xFF, 0xEA, 0x9A, 205),
    # ghost duplicate: fill and rim, cyan and amber (mostly transparent)
    'i': (0x50, 0xC0, 0xFF, 125),
    'j': (0xFF, 0xB0, 0x30, 150),
    'k': (0x9C, 0xE8, 0xFF, 175),
    'l': (0xFF, 0xD0, 0x80, 175),
    'n': (0x20, 0x30, 0x88, 225),
    'N': (0x44, 0x58, 0xB0, 225),  # deep indigo feather bars
    'C': (0x4F, 0xE3, 0xFF, 255),  # Lucid cyan (opaque): the equator ring
    'w': (0xF4, 0xFC, 0xFF, 255),
    'p': (0x06, 0x0E, 0x28, 255),  # eye white highlight, pupil
    'y': (0xFF, 0xD2, 0x58, 255),
    'Y': (0xC8, 0x82, 0x20, 255),  # beak and talons
    'm': (0xFF, 0xFF, 0xFF, 255),
    'M': (0x9C, 0xEE, 0xFF, 170),  # orbiting sphere core, trail
    's': (0x06, 0x10, 0x30, 100),  # ground shadow
    # emote extras
    'r': (0xFF, 0x6F, 0xA8, 255),
    'R': (0xB8, 0x2E, 0x68, 255),
    'x': (0xFF, 0xC2, 0xDA, 255),
    'u': (0xFF, 0x4A, 0x2A, 255),
    'U': (0x9C, 0x1E, 0x14, 255),
    'v': (0xFF, 0xD8, 0x5C, 255),
    'V': (0xFF, 0xFB, 0xD0, 255),
    't': (0x7F, 0xD0, 0xFF, 255),
    'T': (0x3A, 0x8F, 0xD0, 255),
    'q': (0xE8, 0xF0, 0xFF, 255),
    'Q': (0x8A, 0x9C, 0xD0, 255),
}
CYAN_RAMP = 'abcd'
AMBER_RAMP = 'efgh'
BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]

BODY_CENTER_X = 16.0
BODY_RADIUS_X = 7.6
BODY_RADIUS_Y = 9.6
BODY_BASE_Y = 26.2
LIGHT = (-0.5, -0.62, 0.6)
LIGHT_LENGTH = math.sqrt(sum(component * component for component in LIGHT))
LIGHT = tuple(component / LIGHT_LENGTH for component in LIGHT)


class Pose(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str = 's'
    body_dx: float = 0.0
    body_dy: float = 0.0
    squash: float = 1.0
    state: float = 0.0  # 0 cyan, 1 amber, between: dithered flicker
    orbit: float | None = 0.0  # orbiting sphere angle in degrees, None hides it
    orbit_radius: float = 11.0
    trail: bool = True
    ghost: bool = True
    ghost_dx: float | None = None  # None: placed by the facing
    ghost_dy: float = -1.0
    ghost_alpha_boost: bool = False
    wings: str = 'folded'  # folded or spread
    flap: float = 0.0  # spread wings: +1 up-stroke, -1 down-stroke
    wing_length: float = 12.0
    left_lift: int = 0
    right_lift: int = 0
    legs: str = 'stand'  # stand or dangle
    shadow: float = 1.0
    tuft_dy: float = 0.0  # positive lowers the ear tufts
    tuft_spread: float = 0.0
    tail_swing: float = 0.0
    openness: float = 1.0
    openness_far: float | None = None  # second eye (the +1 side) if different
    slant: float = 0.0  # lid slant: positive angry, negative sad
    eye_style: str = 'normal'  # normal, happy, closed, heart, dizzy
    look_dx: int = 0
    look_dy: int = 0
    beak_open: int = 0
    blush: int = 0
    ring: bool = True
    ring_color: str = 'C'
    sway: float = 0.0  # lean of the head in pixels (top shifts sideways)


def new_canvas():
    return [[KEY] * 32 for _ in range(32)]


def put(canvas, x, y, glyph):
    x = int(round(x))
    y = int(round(y))
    if 0 <= x < 32 and 0 <= y < 32:
        canvas[y][x] = glyph


def stamp(canvas, x, y, rows, legend):
    for row_index, row in enumerate(rows):
        for column_index, character in enumerate(row):
            if character != '.':
                put(canvas, x + column_index, y + row_index, legend.get(character, character))


def point_in_polygon(px, py, points):
    inside = False
    count = len(points)
    for index in range(count):
        x0, y0 = points[index]
        x1, y1 = points[(index + 1) % count]
        if (y0 > py) != (y1 > py) and px < (x1 - x0) * (py - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def polygon_mask(points):
    mask = set()
    for y in range(32):
        for x in range(32):
            if point_in_polygon(x + 0.5, y + 0.5, points):
                mask.add((x, y))
    return mask


def state_ramp(state, x, y):
    if state <= 0.0:
        return CYAN_RAMP
    if state >= 1.0:
        return AMBER_RAMP
    sweep = min(1.0, max(0.0, (x + y - 8) / 40.0))
    threshold = 0.04 + 0.8 * sweep + 0.14 * (BAYER[y % 4][x % 4] + 0.5) / 16
    return AMBER_RAMP if state > threshold else CYAN_RAMP


def shade_level(lambert):
    if lambert < -0.05:
        return 0
    if lambert < 0.32:
        return 1
    if lambert < 0.64:
        return 2
    return 3


class Frame(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    center_x: float
    center_y: float
    radius_x: float
    radius_y: float
    theta: float


def visual_theta(degrees):
    return degrees * 0.84 if abs(degrees) <= 90 else degrees


def frame_for(pose):
    radius_y = BODY_RADIUS_Y * pose.squash
    base = BODY_BASE_Y + pose.body_dy
    return Frame(
        center_x=BODY_CENTER_X + pose.body_dx,
        center_y=base - radius_y,
        radius_x=BODY_RADIUS_X,
        radius_y=radius_y,
        theta=math.radians(visual_theta(THETA[pose.direction])),
    )


def sphere_point(frame, azimuth, elevation):
    normal_x = math.cos(elevation) * math.sin(azimuth)
    normal_y = -math.sin(elevation)
    normal_z = math.cos(elevation) * math.cos(azimuth)
    return (
        frame.center_x + normal_x * frame.radius_x,
        frame.center_y + normal_y * frame.radius_y,
        normal_z,
    )


def body_mask_value(frame, x, y, sway=0.0):
    """Normalized ellipse coordinates for a teardrop, narrower toward the base; None outside."""
    normal_y = (y + 0.5 - frame.center_y) / frame.radius_y
    lean = sway * max(0.0, -normal_y)
    normal_x = (x + 0.5 - frame.center_x - lean) / frame.radius_x
    narrowing = 1.0 - 0.16 * max(0.0, normal_y)
    if abs(normal_y) >= 1.0 or (normal_x / narrowing) ** 2 + normal_y**2 > 1.0:
        return None
    return normal_x / narrowing, normal_y


def body_normal(frame, x, y, sway=0.0):
    value = body_mask_value(frame, x, y, sway)
    if value is None:
        return None
    normal_x, normal_y = value
    squared = normal_x * normal_x + normal_y * normal_y
    normal_z = math.sqrt(max(0.03, 1 - squared))
    length = math.sqrt(squared + normal_z * normal_z)
    return normal_x / length, normal_y / length, normal_z / length


def body_mask(frame, sway=0.0):
    return {
        (x, y)
        for y in range(32)
        for x in range(32)
        if body_mask_value(frame, x, y, sway) is not None
    }


def inner_outline(canvas, mask, glyph='o'):
    for x, y in mask:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if (x + dx, y + dy) not in mask:
                canvas[y][x] = glyph
                break


def draw_shadow(canvas, pose):
    if pose.shadow <= 0:
        return
    radius_x = 8.0 * pose.shadow
    radius_y = 1.5 * pose.shadow
    for y in range(32):
        for x in range(32):
            if ((x + 0.5 - 16 - pose.body_dx) / radius_x) ** 2 + (
                (y + 0.5 - 29.4) / radius_y
            ) ** 2 <= 1:
                canvas[y][x] = 's'


def ghost_offset(pose, frame):
    if pose.ghost_dx is not None:
        return pose.ghost_dx, pose.ghost_dy
    sine = math.sin(frame.theta)
    if abs(sine) > 0.35:
        return (-5.0 if sine > 0 else 5.0), pose.ghost_dy
    return 5.0, pose.ghost_dy


def draw_ghost(canvas, pose, frame):
    """The faint duplicate in the other state, drawn first so the owl hides it where they overlap."""
    if not pose.ghost:
        return
    offset_x, offset_y = ghost_offset(pose, frame)
    ghost_frame = frame.model_copy(
        update={'center_x': frame.center_x + offset_x, 'center_y': frame.center_y + offset_y}
    )
    fill = 'i' if pose.state >= 0.5 else 'j'
    rim = 'k' if pose.state >= 0.5 else 'l'
    mask = body_mask(ghost_frame, pose.sway)
    for x, y in mask:
        canvas[y][x] = fill
    inner_outline(canvas, mask, rim)
    # ghost tufts and eyes, so it reads as a second owl rather than a smudge
    for side in (-1, 1):
        base_x, base_y, _ = sphere_point(
            ghost_frame, frame.theta + side * math.radians(38), math.radians(62)
        )
        put(canvas, base_x, base_y - 1, rim)
        put(canvas, base_x + side * 0.6, base_y - 2, rim)
    for ex, ey, depth, _ in eye_positions(ghost_frame):
        if depth > 0.2:
            put(canvas, ex, ey, rim)
            put(canvas, ex + 1, ey, rim)


def draw_orbit(canvas, pose, frame, front):
    if pose.orbit is None:
        return
    phase = math.radians(pose.orbit)
    if (math.sin(phase) >= 0) != front:
        return
    radius = pose.orbit_radius

    def position(angle):
        return (
            frame.center_x + radius * math.cos(angle),
            frame.center_y + 1.5 + 3.4 * math.sin(angle) - 2.6 * math.cos(angle),
        )

    if pose.trail:
        for step in (1, 2, 3):
            trail_x, trail_y = position(phase - math.radians(14 * step))
            put(canvas, trail_x, trail_y, 'M')
    center_x, center_y = position(phase)
    for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1), (-1, 0), (0, -1)):
        put(
            canvas,
            center_x + dx - 0.5,
            center_y + dy - 0.5,
            'm' if (dx, dy) in ((0, 0), (-1, 0), (0, -1)) else 'C',
        )


def draw_tail(canvas, pose, frame, after):
    az = frame.theta + math.pi
    base_x, base_y, depth = sphere_point(frame, az, math.radians(-12))
    if (depth > 0.15) != after:
        return
    backness = max(0.0, -math.cos(frame.theta))
    tip_x, tip_y, _ = sphere_point(frame, az, math.radians(-52 + 17 * abs(math.sin(frame.theta))))
    tip_x += -math.sin(frame.theta) * 4.0 + pose.tail_swing
    tip_y += 1.0 + 3.2 * backness
    direction_x, direction_y = tip_x - base_x, tip_y - base_y
    length = math.hypot(direction_x, direction_y) or 1.0
    perp_x, perp_y = -direction_y / length, direction_x / length
    root_half = 1.8 + 0.8 * backness
    tip_half = 2.6 + 1.8 * backness
    points = [
        (base_x - perp_x * root_half, base_y - perp_y * root_half),
        (base_x + perp_x * root_half, base_y + perp_y * root_half),
        (tip_x + perp_x * tip_half, tip_y + perp_y * tip_half),
        (tip_x + direction_x / length * 1.0, tip_y + 1.6),
        (tip_x - perp_x * tip_half, tip_y - perp_y * tip_half),
    ]
    mask = polygon_mask(points)
    for x, y in mask:
        distance = math.hypot(x + 0.5 - base_x, y + 0.5 - base_y)
        ramp = state_ramp(pose.state, x, y)
        stripe = int(distance / 1.8) % 2 == 0
        canvas[y][x] = 'n' if stripe else ramp[1]
        side = (x + 0.5 - base_x) * perp_x + (y + 0.5 - base_y) * perp_y
        if abs(side) < 0.55:
            canvas[y][x] = ramp[2]
    inner_outline(canvas, mask)


def draw_legs(canvas, pose, frame):
    theta = frame.theta
    spread = 1.8 + 2.3 * abs(math.cos(theta))
    bottom = frame.center_y + frame.radius_y
    for side, lift in ((-1, pose.left_lift), (1, pose.right_lift)):
        leg_x = frame.center_x + side * spread - math.sin(theta) * side * 0.0
        foot_y = bottom + 2.3 - lift
        for y in range(int(bottom - 2), int(foot_y) + 1):
            put(canvas, leg_x, y, 'Y')
        direction = 1 if math.sin(theta) > 0.3 else -1 if math.sin(theta) < -0.3 else side
        if math.cos(theta) < -0.3 and abs(math.sin(theta)) < 0.3:
            direction = side
        put(canvas, leg_x, foot_y, 'y')
        put(canvas, leg_x + direction, foot_y, 'y')
        put(canvas, leg_x + 2 * direction, foot_y, 'Y')


def body_glyph(pose, frame, x, y):
    normal = body_normal(frame, x, y, pose.sway)
    if normal is None:
        return None
    normal_x, normal_y, normal_z = normal
    theta = frame.theta
    owl_a = normal_x * math.cos(theta) - normal_z * math.sin(theta)
    owl_c = normal_x * math.sin(theta) + normal_z * math.cos(theta)
    up = -normal_y
    lambert = normal_x * LIGHT[0] + normal_y * LIGHT[1] + normal_z * LIGHT[2]
    level = shade_level(lambert)
    ramp = state_ramp(pose.state, x, y)
    front = owl_c
    glyph_level = level
    if front > 0.35 and -0.55 < up < 0.2:  # pale belly
        glyph_level = min(3, level + 1)
        if (y + int(abs(owl_a) * 4)) % 3 == 0:
            glyph_level = max(0, level - 1)  # chevron belly bars
    elif front < -0.15:  # back: deeper, with scalloped bars
        if (y + int(abs(owl_a) * 3)) % 3 == 0 and up < 0.7:
            return 'n' if level < 2 else 'N', level
        glyph_level = max(0, level - (1 if level > 1 else 0))
    glyph = ramp[glyph_level]
    if pose.ring and abs(owl_a * 0.45 + up * 0.85 + 0.45) < 0.085 and up < -0.12 and (front > -0.9):
        glyph = pose.ring_color
    return glyph, level


def draw_body(canvas, pose, frame):
    for y in range(32):
        for x in range(32):
            result = body_glyph(pose, frame, x, y)
            if result:
                canvas[y][x] = result[0]
    mask = body_mask(frame, pose.sway)
    inner_outline(canvas, mask)


def draw_wings_folded(canvas, pose, frame):
    theta = frame.theta
    for side in (-1, 1):
        wing_azimuth = theta + side * math.radians(82 + 40 * max(0.0, -math.cos(theta)))
        for y in range(32):
            for x in range(32):
                normal = body_normal(frame, x, y, pose.sway)
                if not normal:
                    continue
                normal_x, normal_y, normal_z = normal
                if normal_z < 0.02:
                    continue
                azimuth = math.atan2(normal_x, normal_z)
                elevation = math.asin(max(-1, min(1, -normal_y)))
                delta = (azimuth - wing_azimuth + math.pi) % (2 * math.pi) - math.pi
                oval = (delta / math.radians(28)) ** 2 + ((elevation + 0.12) / 0.78) ** 2
                if oval < 1.0:
                    lambert = normal_x * LIGHT[0] + normal_y * LIGHT[1] + normal_z * LIGHT[2]
                    level = shade_level(lambert)
                    ramp = state_ramp(pose.state, x, y)
                    glyph = ramp[max(0, level - 1)]
                    if (y + (x // 2)) % 3 == 0 and elevation < 0.15:
                        glyph = 'n' if level < 2 else 'N'
                    if oval > 0.78:
                        glyph = 'n'
                    canvas[y][x] = glyph


def wing_geometry(pose, frame, side):
    """Root, direction and depth of one spread wing, in screen space."""
    theta = frame.theta
    flap_angle = (
        math.radians(18 + 52 * pose.flap) if pose.flap >= 0 else math.radians(18 + 66 * pose.flap)
    )
    length = pose.wing_length
    root_x = frame.center_x + side * max(abs(math.cos(theta)), 0.2) * 5.0 * (
        1 if math.cos(theta) * side >= 0 else 1
    )
    root_x = frame.center_x + side * math.cos(theta) * 4.5
    root_y = frame.center_y - 1.5
    sweep = 0.78 * length
    vx = (
        side * math.cos(theta) * math.cos(flap_angle) * length
        - math.sin(theta) * math.cos(flap_angle) * sweep
    )
    vy = -math.sin(flap_angle) * length
    depth = -math.sin(theta) * side
    return root_x, root_y, vx, vy, depth


def draw_wing(canvas, pose, frame, side):
    root_x, root_y, vx, vy, _ = wing_geometry(pose, frame, side)
    length = math.hypot(vx, vy) or 1.0
    base_angle = math.atan2(vy, vx)
    spread = math.radians(30)
    perp_x, perp_y = -vy / length, vx / length
    points = [(root_x - perp_x * 2.4, root_y - perp_y * 2.4)]
    feathers = 7
    tips = []
    for index in range(feathers):
        fraction = index / (feathers - 1)
        angle = base_angle + (fraction - 0.5) * 2 * spread
        reach = length * [0.82, 0.96, 0.84, 1.0, 0.86, 0.94, 0.72][index]
        tip = (
            min(max(root_x + math.cos(angle) * reach, 2.0), 29.5),
            min(max(root_y + math.sin(angle) * reach, 2.0), 29.0),
        )
        tips.append(tip)
        points.append(tip)
    points.append((root_x + perp_x * 2.4, root_y + perp_y * 2.4))
    clamped = [(min(max(px, 2.0), 29.5), min(max(py, 2.0), 29.0)) for px, py in points]
    mask = polygon_mask(clamped)
    for x, y in mask:
        distance = math.hypot(x + 0.5 - root_x, y + 0.5 - root_y) / length
        along = ((x + 0.5 - root_x) * vx + (y + 0.5 - root_y) * vy) / (length * length)
        across = ((x + 0.5 - root_x) * (-vy) + (y + 0.5 - root_y) * vx) / (length * length)
        ramp = state_ramp(
            1.0 - pose.state, x, y
        )  # wings show the other state, so they read against the body
        level = 2 if across * (1 if vx >= 0 else -1) < 0.0 else 1
        if pose.flap > 0.3:
            level = min(3, level + 1)
        glyph = ramp[level]
        if along > 0.62:
            glyph = ramp[max(0, level - 1)]
            if int(distance * 10) % 2 == 0:
                glyph = 'N'
        if along > 0.9:
            glyph = 'n'
        canvas[y][x] = glyph
    for index, (tip_x, tip_y) in enumerate(tips):
        if index % 2 == 1:  # darker feather ribs make the wing read as feathers, not a wedge
            steps = 12
            for step in range(int(steps * 0.4), steps):
                fraction = step / steps
                px = int(root_x + (tip_x - root_x) * fraction)
                py = int(root_y + (tip_y - root_y) * fraction)
                if (px, py) in mask:
                    canvas[py][px] = 'N'
    inner_outline(canvas, mask)


def eye_positions(frame):
    positions = []
    for side in (-1, 1):
        azimuth = frame.theta + side * math.radians(31)
        x, y, depth = sphere_point(frame, azimuth, math.radians(20))
        positions.append((x, y, depth, side))
    return positions


def draw_tufts(canvas, pose, frame):
    for side in (-1, 1):
        azimuth = frame.theta + side * math.radians(40)
        base_x, base_y, depth = sphere_point(frame, azimuth, math.radians(58))
        base_x += pose.sway * 0.9
        base_y += pose.tuft_dy * 0.5
        outward = side * (1.0 + pose.tuft_spread) * (0.4 + 0.6 * abs(math.cos(frame.theta)))
        if abs(math.cos(frame.theta)) < 0.3:
            outward = -math.sin(frame.theta) * 0.5
        tip_x = base_x + outward * 1.2
        tip_y = base_y - 4.6 + pose.tuft_dy
        steps = 6
        for step in range(steps + 1):
            fraction = step / steps
            x = base_x + (tip_x - base_x) * fraction
            y = base_y + (tip_y - base_y) * fraction
            ramp = state_ramp(pose.state, int(x), int(y))
            put(canvas, x, y, 'n' if step > steps - 2 else ramp[1])
            if step < steps - 1:
                put(canvas, x - (1 if side < 0 else -1) * 1, y, ramp[2] if step > 1 else ramp[1])
            if step < 2:
                put(canvas, x + (1 if side < 0 else -1) * 1, y, ramp[1])


def draw_face(canvas, pose, frame):
    theta = frame.theta
    elevation_face = math.radians(18)
    face_x = math.cos(elevation_face) * math.sin(theta)
    face_y = -math.sin(elevation_face)
    face_z = math.cos(elevation_face) * math.cos(theta)
    threshold = math.cos(math.radians(43))
    eyes = eye_positions(frame)
    for y in range(32):
        for x in range(32):
            normal = body_normal(frame, x, y, pose.sway)
            if not normal:
                continue
            normal_x, normal_y, normal_z = normal
            if normal_z < 0.02:
                continue
            value = normal_x * face_x + normal_y * face_y + normal_z * face_z
            near_eye = any(
                depth > 0.1 and math.hypot(x + 0.5 - ex, y + 0.5 - ey) < 4.6
                for ex, ey, depth, _ in eyes
            )
            if value > threshold and near_eye:
                lambert = normal_x * LIGHT[0] + normal_y * LIGHT[1] + normal_z * LIGHT[2]
                level = shade_level(lambert)
                ramp = state_ramp(pose.state, x, y)
                canvas[y][x] = ramp[min(3, max(2, level + 1))]
    face_center = sphere_point(frame, theta, elevation_face)
    for ex, ey, depth, side in eyes:
        if depth > 0.12:
            draw_eye(canvas, pose, ex, ey, depth, face_center[0], side)
    draw_beak(canvas, pose, frame)
    if pose.blush:
        for ex, ey, depth, side in eyes:
            if depth > 0.3:
                for dx in (-1, 0, 1):
                    put(canvas, ex + dx, ey + 3.6, 'r')


def draw_eye(canvas, pose, center_x, center_y, depth, face_center_x, side):
    half_width = 2.9 * (0.35 + 0.65 * depth)
    half_height = 3.0
    center_x += pose.look_dx * 0.0
    openness = pose.openness if (side < 0 or pose.openness_far is None) else pose.openness_far
    inner_sign = 1 if face_center_x > center_x else -1
    if abs(face_center_x - center_x) < 0.4:
        inner_sign = -side
    style = pose.eye_style
    cx_int = int(center_x)
    cy_int = int(center_y)
    iris_state = 1.0 - pose.state
    if style == 'happy':
        for x in range(int(center_x - half_width - 0.5), int(center_x + half_width + 1.5)):
            t = (x + 0.5 - center_x) / (half_width + 0.5)
            put(canvas, x, center_y + 1.0 - round(2.0 * (1 - t * t)), 'o')
        return
    if style == 'closed':
        for x in range(int(center_x - half_width - 0.5), int(center_x + half_width + 1.5)):
            t = (x + 0.5 - center_x) / (half_width + 0.5)
            put(canvas, x, center_y + 0.5 + round(1.4 * (1 - t * t)), 'o')
        return
    if style == 'heart':
        heart = ['.r.r.', 'rxrrr', 'rrrrr', '.rrr.', '..r..']
        stamp(canvas, center_x - 2, center_y - 2.0, heart, {'x': 'x', 'r': 'r'})
        return
    for y in range(int(center_y - half_height - 1), int(center_y + half_height + 2)):
        for x in range(int(center_x - half_width - 1), int(center_x + half_width + 2)):
            normal_x = (x + 0.5 - center_x) / (half_width + 0.3)
            normal_y = (y + 0.5 - center_y) / half_height
            squared = normal_x * normal_x + normal_y * normal_y
            if squared > 1.0:
                continue
            lid_line = center_y + half_height - openness * 2 * half_height
            lid_line += pose.slant * inner_sign * (x + 0.5 - center_x) * 1.1
            if y + 0.5 < lid_line - 0.6:
                canvas[y][x] = state_ramp(pose.state, x, y)[2]
                continue
            if squared > 0.66 or y + 0.5 < lid_line:
                canvas[y][x] = 'o'
                continue
            iris = state_ramp(iris_state, x, y)
            canvas[y][x] = iris[2] if normal_y < 0 else iris[1]
            if style == 'dizzy':
                canvas[y][x] = iris[3]
    if style == 'dizzy':
        for dx, dy in ((0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1)):
            if (dx, dy) != (1, -1):
                put(canvas, cx_int + dx, cy_int + dy, 'p')
        put(canvas, cx_int, cy_int, 'w')
        return
    pupil_x = cx_int + pose.look_dx + (1 if inner_sign > 0 else 0) * 0
    pupil_y = cy_int + pose.look_dy
    if openness > 0.35:
        for dx in (0, 1):
            for dy in (0, 1):
                if canvas[pupil_y + dy][pupil_x + dx - 1 + 0] in 'efghabcd':
                    canvas[pupil_y + dy][pupil_x + dx - 1] = 'p'
        if canvas[pupil_y - 1][pupil_x - 1] in 'efghabcdp':
            canvas[pupil_y - 1][pupil_x - 1] = 'w'


def draw_beak(canvas, pose, frame):
    theta = frame.theta
    x, y, depth = sphere_point(frame, theta, math.radians(1))
    if depth < 0.1:
        return
    x += 0.0
    direction_sign = 1 if math.sin(theta) > 0 else -1
    base = int(round(x)) - (0 if abs(math.sin(theta)) < 0.45 else direction_sign)
    row = int(round(y + 1))
    front = abs(math.sin(theta)) < 0.45
    if front:
        put(canvas, base - 1, row, 'y')
        put(canvas, base, row, 'y')
        if pose.beak_open:
            put(canvas, base - 1, row + 1, 'p')
            put(canvas, base, row + 1, 'p')
            put(canvas, base - 1, row + 2, 'Y')
            put(canvas, base, row + 2, 'Y')
        else:
            put(canvas, base - 1, row + 1, 'Y')
            put(canvas, base, row + 1, 'y')
    else:
        direction = 1 if math.sin(theta) > 0 else -1
        put(canvas, base, row, 'y')
        put(canvas, base + direction, row, 'y')
        put(canvas, base + direction * 2, row + 1, 'Y')
        put(canvas, base + direction, row + 1, 'Y')
        if pose.beak_open:
            put(canvas, base + direction, row + 2, 'y')
            put(canvas, base + direction, row + 1, 'p')


def draw_qubit(pose, overlay=None):
    canvas = new_canvas()
    frame = frame_for(pose)
    draw_shadow(canvas, pose)
    draw_ghost(canvas, pose, frame)
    draw_orbit(canvas, pose, frame, front=False)
    spread = pose.wings == 'spread'
    wing_sides = []
    if spread:
        for side in (-1, 1):
            depth = wing_geometry(pose, frame, side)[4]
            wing_sides.append((depth, side))
        wing_sides.sort()
        for depth, side in wing_sides:
            if depth < -0.6:
                draw_wing(canvas, pose, frame, side)
    draw_tail(canvas, pose, frame, after=False)
    if pose.legs == 'dangle' or True:
        draw_legs(canvas, pose, frame)
    draw_body(canvas, pose, frame)
    draw_tail(canvas, pose, frame, after=True)
    if not spread:
        draw_wings_folded(canvas, pose, frame)
    draw_tufts(canvas, pose, frame)
    draw_face(canvas, pose, frame)
    if spread:
        for depth, side in wing_sides:
            if depth >= -0.6:
                draw_wing(canvas, pose, frame, side)
    draw_orbit(canvas, pose, frame, front=True)
    if overlay:
        overlay(canvas)
    return [''.join(row) for row in canvas]


# Small bitmaps for the emote overlays ('.' is transparent).
HEART = ['.r.r.', 'rxrrr', 'rrrrr', '.rrr.', '..r..']
HEART_TINY = ['r.r', 'rrr', '.r.']
SPARKLE = ['.v.', 'vVv', '.v.']
SPARK_DOT = ['V']
BANG = ['u', 'u', 'u', '.', 'u']
QUESTION = ['.TT.', 'T..T', '..T.', '.T..', '....', '.T..']
ZED = ['qqq', '..q', '.q.', 'q..', 'qqq']
ZED_SMALL = ['qq', '.q', 'qq']
ANGER = ['u.u', '.u.', 'u.u']
STEAM = ['.q.', 'qqq', '.q.']
BULB = ['..vVv..', '.vVVVv.', 'vVVVVVv', 'vVVVVVv', '.vVVVv.', '..vVv..', '...Q...', '...Q...']
RAYS = [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0)]
