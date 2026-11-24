"""Grimwire: the scholarly owl.  Palette and reusable drawing functions (32x32 glyph grids).

Everything is drawn in a canonical "facing east" frame.  West-facing directions set
``Canvas.mirror``: ``Canvas.put`` flips x on write and the shading light is flipped with it, so
the light stays at the upper left of the screen and nothing reads backwards.

Layers (bottom to top): shadow, body (outlined from its silhouette), effects (never outlined).
Call ``finish(canvas, halo=...)`` last: it composes the layers, adds the outline and the halo and
returns 32 strings of 32 glyphs.  See MODEL.md for the API and the glyph reservations.
"""

import math

from pydantic import BaseModel, ConfigDict

SIZE = 32
KEY = '@'

# glyph -> (red, green, blue, alpha).  Base palette: 27 entries including the key.
PALETTE = {
    '@': (255, 0, 255, 255),  # transparency key
    'o': (27, 16, 48, 255),  # outline
    'v': (54, 32, 94, 255),  # violet shadow
    'V': (90, 58, 150, 255),  # violet
    'u': (128, 89, 196, 255),  # violet light
    'U': (168, 131, 230, 255),  # violet highlight
    'r': (85, 40, 15, 255),  # copper dark
    'R': (148, 69, 28, 255),  # copper
    'q': (207, 117, 54, 255),  # copper light
    'Q': (242, 165, 92, 255),  # copper highlight
    'p': (107, 90, 64, 255),  # parchment shade
    'P': (176, 154, 106, 255),  # parchment
    'h': (224, 205, 154, 255),  # parchment light
    'H': (247, 237, 203, 255),  # parchment highlight
    'y': (126, 94, 18, 255),  # brass dark
    'Y': (234, 194, 62, 255),  # brass
    'b': (240, 160, 48, 255),  # beak, feet
    'B': (176, 102, 28, 255),  # beak, feet dark
    'c': (79, 227, 255, 255),  # Lucid cyan
    'C': (214, 252, 255, 255),  # hot core
    'd': (24, 110, 140, 255),  # dim cyan
    'e': (47, 169, 204, 255),  # mid cyan
    'D': (13, 39, 51, 255),  # rune plate, eye socket
    'k': (199, 140, 255, 255),  # violet spark
    's': (0, 0, 0, 80),  # ground shadow
    'a': (79, 227, 255, 70),  # halo, inner
    'A': (79, 227, 255, 30),  # halo, outer
}
DIRECTIONS = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
# direction -> (view drawn in the canonical frame, mirrored?)
DIRECTION_VIEWS = {
    's': ('s', False),
    'se': ('se', False),
    'e': ('e', False),
    'ne': ('ne', False),
    'n': ('n', False),
    'nw': ('ne', True),
    'w': ('e', True),
    'sw': ('se', True),
}
# Per view: head and body shift, head and body half widths, face disc shift and half width.
VIEW_GEOMETRY = {
    's': dict(
        head_shift=0.0, head_rx=10.0, body_shift=0.0, body_rx=10.5, face_shift=0.0, face_rx=8.6
    ),
    'se': dict(
        head_shift=1.0, head_rx=9.6, body_shift=0.6, body_rx=10.2, face_shift=3.6, face_rx=7.2
    ),
    'e': dict(
        head_shift=1.5, head_rx=9.2, body_shift=1.0, body_rx=9.4, face_shift=7.5, face_rx=5.0
    ),
    'ne': dict(
        head_shift=1.0, head_rx=9.6, body_shift=0.6, body_rx=10.2, face_shift=0.0, face_rx=0.0
    ),
    'n': dict(
        head_shift=0.0, head_rx=10.0, body_shift=0.0, body_rx=10.5, face_shift=0.0, face_rx=0.0
    ),
}
CENTER_X = 15.5


class Pose(BaseModel):
    """Everything that varies between frames of the same direction."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    direction: str = 's'
    body_dy: int = 0  # whole body up (negative) or down: hops, flying lift
    head_dx: int = 0  # head tilt sideways, relative to the body
    head_dy: int = 0  # head up (negative) or down: breathing, nods
    tuft_wiggle: int = 0  # 0 or 1: the wire ear tufts sway
    left_foot_lift: int = 0  # pixels the screen-left foot is raised
    right_foot_lift: int = 0

    @property
    def view(self) -> str:
        return DIRECTION_VIEWS[self.direction][0]

    @property
    def mirror(self) -> bool:
        return DIRECTION_VIEWS[self.direction][1]


class Canvas:
    """Three 32x32 layers plus the mirror flag; ``put`` takes canonical coordinates."""

    def __init__(self, *, mirror=False):
        self.mirror = mirror
        self.light_x = 1 if mirror else -1  # canonical x direction of the light
        self.layers = {
            name: [[None] * SIZE for _ in range(SIZE)] for name in ('shadow', 'body', 'effects')
        }

    def put(self, x, y, glyph, layer='body'):
        x, y = int(x), int(y)
        if 0 <= x < SIZE and 0 <= y < SIZE:
            self.layers[layer][y][SIZE - 1 - x if self.mirror else x] = glyph

    def get(self, x, y, layer='body'):
        x, y = int(x), int(y)
        if 0 <= x < SIZE and 0 <= y < SIZE:
            return self.layers[layer][y][SIZE - 1 - x if self.mirror else x]
        return None


def new_canvas(direction):
    return Canvas(mirror=DIRECTION_VIEWS[direction][1])


# ---------------------------------------------------------------- primitives


def inside_ellipse(x, y, center_x, center_y, radius_x, radius_y):
    return ((x - center_x) / radius_x) ** 2 + ((y - center_y) / radius_y) ** 2 <= 1.0


def shade_index(canvas, x, y, center_x, center_y, radius_x, radius_y):
    """0 (darkest) to 3 (lightest): the surface normal of an ellipsoid lit from the upper left."""
    normal_x = (x - center_x) / radius_x
    normal_y = (y - center_y) / radius_y
    lit = normal_x * canvas.light_x * 0.55 - normal_y * 0.75
    return 3 if lit > 0.5 else 2 if lit > 0.1 else 1 if lit > -0.35 else 0


def fill_ellipse(canvas, center_x, center_y, radius_x, radius_y, glyph, layer='body', clip=None):
    for y in range(SIZE):
        for x in range(SIZE):
            if inside_ellipse(x, y, center_x, center_y, radius_x, radius_y) and (
                clip is None or clip(x, y)
            ):
                canvas.put(x, y, glyph(x, y) if callable(glyph) else glyph, layer)


def fill_polygon(canvas, points, glyph, layer='body'):
    for y in range(SIZE):
        for x in range(SIZE):
            crossings = 0
            for index, (x1, y1) in enumerate(points):
                x2, y2 = points[(index + 1) % len(points)]
                if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                    crossings += 1
            if crossings % 2:
                canvas.put(x, y, glyph(x, y) if callable(glyph) else glyph, layer)


def draw_line(canvas, start, end, glyph, layer='body'):
    steps = max(abs(end[0] - start[0]), abs(end[1] - start[1]), 1)
    for step in range(steps + 1):
        canvas.put(
            round(start[0] + (end[0] - start[0]) * step / steps),
            round(start[1] + (end[1] - start[1]) * step / steps),
            glyph,
            layer,
        )


# ---------------------------------------------------------------- geometry


def geometry(pose):
    base = VIEW_GEOMETRY[pose.view]
    return dict(
        base,
        body_cx=CENTER_X + base['body_shift'],
        body_cy=19.5 + pose.body_dy,
        body_ry=9.0,
        head_cx=CENTER_X + base['head_shift'] + pose.head_dx,
        head_cy=10.5 + pose.body_dy + pose.head_dy,
        head_ry=7.0,
    )


# ---------------------------------------------------------------- parts


def draw_shadow(canvas, *, center_x=CENTER_X, center_y=30.4, radius_x=10.0, radius_y=1.7):
    """Ground shadow (translucent).  Flyers pass a smaller radius_x and a lower center_y."""
    fill_ellipse(canvas, center_x, center_y, radius_x, radius_y, 's', layer='shadow')


def draw_tail(canvas, pose):
    """Copper tail feathers behind the body (every view but south)."""
    geo = geometry(pose)
    shift = pose.body_dy
    view = pose.view

    def paint(x, y):
        return 'q' if (x + y) % 4 == 0 else 'R' if y < 29 + shift else 'r'

    shapes = {
        'se': [(8, 26), (9, 29), (4, 31), (3, 28)],
        'e': [(10, 23), (10, 27), (4, 30), (1, 26)],
        'ne': [(10, 26), (15, 30), (13, 32), (5, 31), (4, 28)],
    }
    if view in shapes:
        fill_polygon(canvas, [(x, y + shift) for x, y in shapes[view]], paint)
    elif view == 'n':
        for x in range(12, 20):
            length = 3 if 13 <= x <= 18 else 2
            for step in range(length):
                canvas.put(x, 28 + shift + step, 'q' if x % 2 else 'R')
            canvas.put(x, 28 + shift + length - 1, 'r')


def draw_body(canvas, pose):
    """Round torso: violet feathers with a faint scallop, shaded from the upper left."""
    geo = geometry(pose)

    def feather(x, y):
        index = shade_index(
            canvas, x, y, geo['body_cx'], geo['body_cy'], geo['body_rx'], geo['body_ry']
        )
        if index in (1, 2) and (x + 2 * (y // 2)) % 4 == 0 and y % 2 == 1:
            index -= 1
        return 'vVuU'[index]

    fill_ellipse(canvas, geo['body_cx'], geo['body_cy'], geo['body_rx'], geo['body_ry'], feather)


def draw_chest(canvas, pose):
    """Parchment chest patch (front views).  The rune plate sits on it."""
    geo = geometry(pose)
    if pose.view in ('ne', 'n'):
        return
    offset = {'s': 0.0, 'se': 3.2, 'e': 7.4}[pose.view]
    center_x = geo['body_cx'] + offset
    center_y = geo['body_cy'] + 2.2
    radius_x = {'s': 7.2, 'se': 5.6, 'e': 3.2}[pose.view]

    def parchment(x, y):
        index = shade_index(canvas, x, y, center_x, center_y, radius_x + 1, 7.5)
        return 'pPhH'[index]

    fill_ellipse(
        canvas,
        center_x,
        center_y,
        radius_x,
        6.8,
        parchment,
        clip=lambda x, y: inside_ellipse(
            x, y, geo['body_cx'], geo['body_cy'], geo['body_rx'] - 0.8, geo['body_ry'] - 0.8
        ),
    )


def rune_projection(pose):
    geo = geometry(pose)
    squash = {'s': 1.0, 'se': 0.72, 'e': 0.28}[pose.view]
    offset = {'s': 0.0, 'se': 3.2, 'e': 7.6}[pose.view]
    return geo['body_cx'] + offset, geo['body_cy'] + 2.3, squash


def rune_ring_positions(pose):
    """Ring cells in clockwise order from the top (for chasing-light animations)."""
    center_x, center_y, squash = rune_projection(pose)
    cells = []
    for y in range(SIZE):
        for x in range(SIZE):
            distance = math.hypot((x - center_x) / squash, y - center_y)
            if 2.0 < distance <= 3.2:
                cells.append((math.atan2(x - center_x, -(y - center_y)) % (2 * math.pi), x, y))
    return [(x, y) for _, x, y in sorted(cells)]


def draw_rune(canvas, pose, *, intensity=2, glow_cells=None):
    """The chest rune: dark plate, cyan ring and core.  intensity 0 (dim) to 3 (blazing).

    glow_cells: optional {(x, y): glyph} overriding ring cells (a chasing trail).
    """
    if pose.view in ('ne', 'n'):
        return
    center_x, center_y, squash = rune_projection(pose)
    ring_glyph = 'deccc'[intensity]
    core_glyph = 'deCCC'[intensity]
    for y in range(SIZE):
        for x in range(SIZE):
            distance = math.hypot((x - center_x) / squash, y - center_y)
            if distance <= 4.3:
                glyph = 'D'
                if 2.0 < distance <= 3.2:
                    glyph = ring_glyph
                elif distance <= 1.1:
                    glyph = core_glyph
                elif distance <= 2.0 and intensity >= 2:
                    glyph = 'd' if squash > 0.5 else 'D'
                elif 3.2 < distance <= 4.3 and intensity == 3:
                    glyph = 'd'
                glyph = (glow_cells or {}).get((x, y), glyph)
                canvas.put(x, y, glyph)
    if pose.view == 's' and intensity >= 1:  # four rune ticks in the plate margin
        for tick_x, tick_y in ((center_x - 0.5, center_y - 4), (center_x + 0.5, center_y - 4)):
            canvas.put(math.floor(tick_x) + 0, tick_y, 'd')


def draw_back_gem(canvas, pose, *, intensity=2):
    """North-facing views: a small cyan gem set in the book's spine so the cyan still shows."""
    if pose.view not in ('ne', 'n'):
        return
    geo = geometry(pose)
    spine_x = spine_position(pose)
    y = int(geo['body_cy'] - 1)
    canvas.put(spine_x, y, 'C' if intensity >= 2 else 'e')
    canvas.put(spine_x, y - 1, 'c' if intensity >= 1 else 'd')
    canvas.put(spine_x, y + 1, 'c' if intensity >= 1 else 'd')
    for dx in (-1, 1):
        canvas.put(spine_x + dx, y, 'Y')


def spine_position(pose):
    geo = geometry(pose)
    return int(math.floor(geo['body_cx'] - (3 if pose.view == 'ne' else 0)))


def draw_cover_panel(canvas, left, top, right, bottom, *, caps=(), etch=True):
    """A book cover seen flat: copper binding border, violet leather, brass corner caps."""

    def paint(x, y):
        edge = x in (left, right) or y in (top, bottom)
        if edge:
            return 'q' if (x + y) % 4 else 'Q'
        index = shade_index(
            canvas,
            x,
            y,
            (left + right) / 2,
            (top + bottom) / 2,
            (right - left) / 2,
            (bottom - top) / 2,
        )
        return 'vVuU'[index]

    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            if (x in (left, right)) and (y in (top, bottom)) and (right - left) > 3:
                continue  # rounded corners
            canvas.put(x, y, paint(x, y))
    if etch and right - left >= 5 and bottom - top >= 5:  # circuit-etched cover: a trace with pads
        draw_line(canvas, (left + 2, top + 2), (right - 2, top + 2), 'U')
        draw_line(canvas, (right - 2, top + 2), (right - 2, bottom - 2), 'U')
        canvas.put(left + 2, top + 2, 'k')
    for corner_x, corner_y in caps:
        canvas.put(corner_x, corner_y, 'Y')
        canvas.put(corner_x + (1 if corner_x == left else -1), corner_y, 'y')
        canvas.put(corner_x, corner_y + (1 if corner_y == top else -1), 'y')


def draw_wings_folded(canvas, pose):
    """Wings folded like closed book covers: side covers in front views, a book back in rear views."""
    geo = geometry(pose)
    top = int(geo['body_cy'] - 5)
    bottom = int(geo['body_cy'] + 7)
    view = pose.view
    if view == 's':
        for side in (-1, 1):
            outer = int(round(CENTER_X + side * 10.4 + (-0.5 if side < 0 else 0.5)))
            outer_x = 5 if side < 0 else 26
            inner_x = 9 if side < 0 else 22
            for y in range(top + 1, bottom):
                for x in range(min(outer_x, inner_x), max(outer_x, inner_x) + 1):
                    if not inside_ellipse(
                        x, y, geo['body_cx'], geo['body_cy'], geo['body_rx'], geo['body_ry']
                    ):
                        continue
                    outermost = not inside_ellipse(
                        x + side, y, geo['body_cx'], geo['body_cy'], geo['body_rx'], geo['body_ry']
                    )
                    if x == inner_x:
                        glyph = 'h' if top + 2 <= y <= bottom - 2 else 'V'
                    elif outermost:
                        glyph = 'q'
                    else:
                        glyph = 'vVuU'[shade_index(canvas, x, y, outer, geo['body_cy'], 6, 9)]
                    canvas.put(x, y, glyph)
            cap_x = 7 if side < 0 else 24
            canvas.put(cap_x, bottom - 1, 'Y')
            canvas.put(cap_x + side * -1, bottom - 1, 'y')
    elif view == 'se':
        draw_cover_panel(canvas, 4, top + 1, 11, bottom, caps=((4, bottom),))
        for y in range(
            top + 2, bottom - 1
        ):  # the far wing: a sliver of cover and page edge at the right
            canvas.put(25, y, 'h')
            canvas.put(26, y, 'q')
    elif view == 'e':
        draw_cover_panel(canvas, 6, top + 1, 18, bottom, caps=((6, bottom), (18, bottom)))
    elif view == 'ne':
        spine_x = spine_position(pose)
        draw_cover_panel(canvas, 5, top + 1, spine_x - 1, bottom, caps=((5, bottom),))
        draw_cover_panel(canvas, spine_x + 1, top + 1, 25, bottom, caps=((25, bottom),))
        _draw_spine(canvas, spine_x, top + 1, bottom)
    elif view == 'n':
        spine_x = spine_position(pose)
        draw_cover_panel(canvas, 5, top + 1, spine_x - 1, bottom, caps=((5, bottom),))
        draw_cover_panel(canvas, spine_x + 2, top + 1, 26, bottom, caps=((26, bottom),))
        _draw_spine(canvas, spine_x, top + 1, bottom, width=2)


def _draw_spine(canvas, spine_x, top, bottom, width=1):
    for y in range(top, bottom + 1):
        for x in range(spine_x, spine_x + width):
            canvas.put(x, y, 'R' if y % 3 else 'Q')
    for band in range(top + 2, bottom, 4):
        for x in range(spine_x, spine_x + width):
            canvas.put(x, band, 'Y')


def draw_wings_spread(canvas, pose, *, flap=0.0):
    """Wings open like a book.  flap: +1 tips up, 0 level, -1 tips down.

    Front views show the circuit-etched pages (cyan nodes); rear views show the covers.  Draw after
    the body and before the head.
    """
    geo = geometry(pose)
    shoulder_y = geo['body_cy'] - 3
    show_pages = pose.view in ('s', 'se', 'e')

    def wing(root_x, tip_x, near):
        direction = 1 if tip_x > root_x else -1
        tip_y = shoulder_y - 9 * flap - (0 if near else 2)
        span = abs(tip_x - root_x)
        for step in range(span + 1):
            x = root_x + direction * step
            t = step / max(span, 1)
            top = round((shoulder_y - 2) * (1 - t) + tip_y * t)
            bottom = round((shoulder_y + 7) * (1 - t) + (tip_y + 6) * t) + (
                1 if step % 3 == 0 else 0
            )
            for y in range(top, bottom + 1):
                depth = y - top
                if depth == 0:
                    glyph = 'Q'
                elif depth == 1:
                    glyph = 'q'
                elif depth == 2 and show_pages:
                    glyph = 'V'
                elif show_pages:
                    glyph = 'H' if t < 0.25 else 'h'
                    if depth % 3 == 0 and 0.15 < t < 0.9:
                        glyph = 'R'  # etched trace
                    if depth % 3 == 0 and step % 4 == 1 and 0.15 < t < 0.9:
                        glyph = 'c'  # pad node
                    if y == bottom:
                        glyph = 'P'
                else:
                    glyph = 'vVuU'[max(0, min(3, 2 - depth // 3 + (1 if t > 0.5 else 0)))]
                    if depth % 4 == 3:
                        glyph = 'u'
                canvas.put(x, y, glyph)

    view = pose.view
    if view in ('s', 'n'):
        wing(8, 0, True)
        wing(23, 31, True)
    elif view in ('se', 'ne'):
        wing(12, 0, True)
        wing(21, 29, False)
    else:
        wing(14, 0, True)
        wing(17, 26, False)


def draw_feet(canvas, pose):
    """Two feet (south: side by side; profile: one behind the other).  Hidden in back views."""
    if pose.view == 'n':
        return
    base_y = 29
    spec = {
        's': ((9, 'left'), (19, 'right')),
        'se': ((9, 'left'), (18, 'right')),
        'e': ((11, 'left'), (17, 'right')),
        'ne': ((10, 'left'), (17, 'right')),
    }[pose.view]
    for x, side in spec:
        lift = pose.left_foot_lift if side == 'left' else pose.right_foot_lift
        y = base_y - lift
        for dx in range(4):
            canvas.put(x + dx, y, 'b')
        canvas.put(x, y + 1, 'B')
        canvas.put(x + 2, y + 1, 'B')
        canvas.put(x + 3, y + 1, 'B')
        if lift:
            canvas.put(x + 1, y + 1, 'B')


def draw_head(canvas, pose, *, face=True):
    """Head: violet, merged into the body with a contact shadow, parchment face disc in front views."""
    geo = geometry(pose)
    cx, cy, rx, ry = geo['head_cx'], geo['head_cy'], geo['head_rx'], geo['head_ry']
    for y in range(SIZE):  # contact shadow where the head overhangs the body
        for x in range(SIZE):
            if (
                not inside_ellipse(x, y, cx, cy, rx, ry)
                and inside_ellipse(x, y, cx, cy + 0.6, rx + 0.6, ry + 1.4)
                and y > cy
                and canvas.get(x, y) is not None
            ):
                canvas.put(x, y, 'v')

    def head_feather(x, y):
        index = shade_index(canvas, x, y, cx, cy, rx, ry)
        if not geo['face_rx'] and index in (1, 2) and (x + 2 * (y // 2)) % 4 == 2 and y % 2 == 0:
            index -= 1  # nape feather scallops (rear views)
        return 'vVuU'[index]

    fill_ellipse(canvas, cx, cy, rx, ry, head_feather)
    if face and geo['face_rx'] > 0:
        face_cx = CENTER_X + geo['face_shift'] + pose.head_dx
        face_cy = cy + 1.6
        fill_ellipse(
            canvas,
            face_cx,
            face_cy,
            geo['face_rx'],
            5.6,
            lambda x, y: 'pPhh'[
                min(3, shade_index(canvas, x, y, face_cx, face_cy, geo['face_rx'], 5.6) + 1)
            ],
            clip=lambda x, y: inside_ellipse(x, y, cx, cy, rx - 1.1, ry - 0.9),
        )


def draw_ear_tufts(canvas, pose):
    """Wire tufts: two-pixel copper wires curling up and out of the head, tipped with a violet spark."""
    geo = geometry(pose)
    cx, cy = geo['head_cx'], geo['head_cy']
    sides = {'e': (-1, 0), 'ne': (-1, 1), 'se': (-1, 1)}.get(pose.view, (-1, 1))
    spread = {'s': 6, 'n': 6, 'se': 5.5, 'ne': 5.5, 'e': 3}[pose.view]
    for index, side in enumerate(sides):
        if pose.view == 'e' and side == 0:
            side, spread_here, bend = 1, 0.5, 1
        else:
            spread_here, bend = spread, 1
        sway = pose.tuft_wiggle if side > 0 else -pose.tuft_wiggle
        base_x = cx + side * spread_here + (0.5 if side > 0 else -0.5)
        for step in range(4):
            x = base_x + side * (step * 0.9 * bend) + (sway if step >= 2 else 0)
            y = cy - 5.5 - step
            canvas.put(round(x), round(y), 'Q' if step % 2 else 'q')
            canvas.put(round(x) - side, round(y), 'R')
        tip_x = base_x + side * 3.6 * bend + sway
        canvas.put(round(tip_x), max(round(cy - 5.5 - 4), 0), 'k', layer='effects')
        canvas.put(round(tip_x), max(round(cy - 5.5 - 4), 0) + 1, 'k', layer='effects')


def lens_layout(pose):
    """Spectacle lenses as (center_x, center_y, half_width) in canonical coordinates; none when hidden."""
    geo = geometry(pose)
    cy = geo['head_cy'] + 1.5
    dx = pose.head_dx
    return {
        's': [(11 + dx, cy, 3.5), (20 + dx, cy, 3.5)],
        'se': [(13 + dx, cy, 3.5), (22.5 + dx, cy, 2.1)],
        'e': [(21 + dx, cy, 3.5)],
        'ne': [(25.2 + dx, cy, 1.2)],
        'n': [],
    }[pose.view]


def draw_lens(canvas, center_x, center_y, half_width, *, openness=4, brightness=2, glance=0):
    """One brass-rimmed lens with a glowing cyan eye.

    openness: 4 open ... 0 closed (lid rows come down from the top).  brightness: 0 dark ... 3 blazing.
    glance: -1/0/1 shifts the iris sideways.
    """
    half_height = 3.5
    inner_half_width = max(half_width - 1.0, 0.6)

    def ring(x, y):
        return (
            'Y'
            if shade_index(canvas, x, y, center_x, center_y, half_width, half_height) >= 2
            else 'y'
        )

    fill_ellipse(canvas, center_x, center_y, half_width, half_height, ring)
    fill_ellipse(canvas, center_x, center_y, inner_half_width, 2.5, 'D')
    iris_x = center_x + glance * (0.5 if half_width < 3 else 1)
    for y in range(SIZE):
        for x in range(SIZE):
            if inside_ellipse(x, y, center_x, center_y, inner_half_width, 2.5):
                distance = math.hypot((x - iris_x) * (2.5 / inner_half_width), y - center_y)
                thresholds = {
                    3: (1.0, 2.0, 2.4),
                    2: (0.5, 1.5, 2.0),
                    1: (-1, 0.5, 1.6),
                    0: (-1, -1, 0.6),
                }[brightness]
                if distance <= thresholds[0]:
                    glyph = 'C'
                elif distance <= thresholds[1]:
                    glyph = 'c'
                elif distance <= thresholds[2]:
                    glyph = 'e'
                else:
                    glyph = 'd' if brightness else 'D'
                if (
                    x == int(iris_x) - 1
                    and y == int(center_y) - 1
                    and brightness >= 2
                    and half_width >= 3
                ):
                    glyph = 'C'  # specular glint
                canvas.put(x, y, glyph)
    closed_rows = {4: 0, 3: 1, 2: 2, 1: 4, 0: 6}[openness]
    top = int(math.floor(center_y - 2.5))
    for row in range(closed_rows):
        for x in range(SIZE):
            if inside_ellipse(x, top + row, center_x, center_y, inner_half_width, 2.5):
                canvas.put(x, top + row, 'V' if row < closed_rows - 1 or closed_rows >= 6 else 'v')
    if openness == 0:  # closed: a soft cyan line where the lids meet
        for x in range(SIZE):
            if inside_ellipse(x, center_y + 0.5, center_x, center_y, inner_half_width, 2.5):
                canvas.put(x, int(center_y), 'd' if brightness < 2 else 'e')


def draw_eyes(canvas, pose, *, openness=4, brightness=2, glance=0):
    """Spectacles plus eyes for the current view: bridge, temple arms and lenses."""
    layout = lens_layout(pose)
    geo = geometry(pose)
    cy = geo['head_cy'] + 1.5
    if pose.view == 'n':  # temple-arm ends behind the head
        for side in (-1, 1):
            canvas.put(int(CENTER_X + side * 9.4 + (0.5 if side > 0 else -0.5)), int(cy - 0.5), 'y')
        return
    if pose.view in ('s', 'se'):  # bridge
        first, second = layout[0], layout[1]
        for x in range(int(first[0] + first[2]) + 1, int(second[0] - second[2]) + 1):
            canvas.put(x, int(cy) - 1, 'Y')
    if pose.view in ('e', 'ne'):  # temple arm running back toward the ear tuft
        lens_x, _, lens_half = layout[0]
        for x in range(
            int(lens_x - lens_half) - (5 if pose.view == 'e' else 6), int(lens_x - lens_half) + 1
        ):
            canvas.put(x, int(cy) - 2, 'y')
    for index, (lens_x, lens_y, half_width) in enumerate(layout):
        draw_lens(
            canvas,
            lens_x,
            lens_y,
            half_width,
            openness=openness,
            brightness=brightness,
            glance=glance,
        )


def draw_brows(canvas, pose, *, left_raise=0, right_raise=0, slant=1):
    """Bushy copper brows slanting down toward the beak (the scholarly grump).

    raise lifts a brow (screen-left lens first); slant 1 grumpy, 0 level, -1 worried.
    """
    if pose.view in ('n', 'ne'):
        return
    layout = lens_layout(pose)
    for index, (lens_x, lens_y, half_width) in enumerate(layout):
        outer = -1 if (index == 0 and len(layout) == 2) or len(layout) == 1 else 1
        raise_by = left_raise if index == 0 else right_raise
        out_x = lens_x + outer * (half_width + 0.5)
        in_x = lens_x - outer * (half_width - 1)
        out_y = int(lens_y) - 5 - raise_by
        draw_line(canvas, (round(out_x), out_y), (round(in_x), out_y + slant), 'r')
        draw_line(
            canvas, (round(out_x) - outer * -0, out_y + 1), (round(in_x), out_y + 1 + slant), 'R'
        )
        canvas.put(round(out_x), out_y - 1, 'R')  # the bushy outer tuft of the brow


def draw_beak(canvas, pose, *, open_pixels=0):
    """Small hooked beak between and below the lenses.  open_pixels > 0 opens it (talking, gasping)."""
    geo = geometry(pose)
    cy = int(geo['head_cy'] + 1.5)
    view = pose.view
    if view in ('n', 'ne'):
        return
    if view == 's':
        x = 15 + pose.head_dx
        cells = [
            (x, cy + 1),
            (x + 1, cy + 1),
            (x, cy + 2),
            (x + 1, cy + 2),
            (x, cy + 3),
            (x + 1, cy + 3),
        ]
        tip_y = cy + 4
        tip = [(x, tip_y), (x + 1, tip_y)]
    elif view == 'se':
        x = 18 + pose.head_dx
        cells = [(x, cy + 1), (x + 1, cy + 1), (x, cy + 2), (x + 1, cy + 2), (x + 1, cy + 3)]
        tip = [(x + 1, cy + 4)]
    else:
        x = 25 + pose.head_dx
        cells = [(x, cy + 1), (x + 1, cy + 1), (x + 2, cy + 1), (x, cy + 2), (x + 1, cy + 2)]
        tip = [(x + 2, cy + 2), (x + 2, cy + 3)]
    for index, (px, py) in enumerate(cells):
        canvas.put(px, py, 'Q' if index == 0 else 'b')
    for px, py in tip:
        canvas.put(px, py + open_pixels, 'B')
    if open_pixels:
        for px, py in tip:
            for fill in range(1, open_pixels + 1):
                canvas.put(px, py + fill - 1, 'D')


def draw_glow(canvas, strength=1):
    """Marker for finish(): halo strength (0 none, 1 soft, 2 strong).  Applied after the outline."""
    canvas.halo = strength


# ---------------------------------------------------------------- composition


def finish(canvas, *, halo=1):
    """Compose layers, add the outline and halo, and return 32 strings of 32 glyphs."""
    body = canvas.layers['body']
    grid = [row[:] for row in canvas.layers['shadow']]
    solid = [[body[y][x] is not None for x in range(SIZE)] for y in range(SIZE)]

    def near(x, y, distance):
        return any(
            0 <= x + dx < SIZE and 0 <= y + dy < SIZE and solid[y + dy][x + dx]
            for dx in range(-distance, distance + 1)
            for dy in range(-distance, distance + 1)
            if abs(dx) + abs(dy) <= distance
        )

    for y in range(SIZE):
        for x in range(SIZE):
            if solid[y][x]:
                grid[y][x] = body[y][x]
            elif near(x, y, 1) and any(
                0 <= x + dx < SIZE and 0 <= y + dy < SIZE and solid[y + dy][x + dx]
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
            ):
                grid[y][x] = 'o'
    outline = [[grid[y][x] == 'o' for x in range(SIZE)] for y in range(SIZE)]
    if halo:
        for y in range(SIZE):
            for x in range(SIZE):
                if grid[y][x] in (None, 's'):
                    for distance, glyph in ((1, 'a' if halo >= 2 else 'A'), (2, 'A')):
                        if distance == 2 and halo < 2:
                            continue
                        if any(
                            0 <= x + dx < SIZE and 0 <= y + dy < SIZE and outline[y + dy][x + dx]
                            for dx in range(-distance, distance + 1)
                            for dy in range(-distance, distance + 1)
                            if max(abs(dx), abs(dy)) <= distance
                            and (abs(dx) + abs(dy)) <= distance + 0
                        ):
                            grid[y][x] = glyph
                            break
    for y in range(SIZE):
        for x in range(SIZE):
            if canvas.layers['effects'][y][x] is not None:
                grid[y][x] = canvas.layers['effects'][y][x]
    return [''.join(KEY if cell is None else cell for cell in row) for row in grid]


def draw_owl(
    pose,
    *,
    openness=4,
    brightness=2,
    rune_intensity=2,
    halo=1,
    wings='folded',
    flap=0.0,
    shadow=True,
    glow_cells=None,
    glance=0,
    beak_open=0,
    brows=(0, 0),
):
    """The whole owl for one pose, in the standard layer order.  Returns 32 glyph rows."""
    canvas = new_canvas(pose.direction)
    if shadow:
        draw_shadow(canvas)
    draw_tail(canvas, pose)
    draw_body(canvas, pose)
    draw_chest(canvas, pose)
    draw_rune(canvas, pose, intensity=rune_intensity, glow_cells=glow_cells)
    draw_back_gem(canvas, pose, intensity=rune_intensity)
    draw_feet(canvas, pose)
    if wings == 'folded':
        draw_wings_folded(canvas, pose)
    else:
        draw_wings_spread(canvas, pose, flap=flap)
    draw_head(canvas, pose)
    draw_eyes(canvas, pose, openness=openness, brightness=brightness, glance=glance)
    draw_brows(canvas, pose, left_raise=brows[0], right_raise=brows[1])
    draw_beak(canvas, pose, open_pixels=beak_open)
    draw_ear_tufts(canvas, pose)
    return finish(canvas, halo=halo)
