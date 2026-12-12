"""Cantrip's ray caster: ellipsoid parts seen from an orthographic three-quarter top-down camera.

Each pixel keeps the nearest part (a z-buffer), so one 3D model gives every direction.
"""

import math

import numpy as np
from pydantic import BaseModel, ConfigDict

from mascot_demo_art.owls.cantrip.canvas import KEY, Canvas
from mascot_demo_art.owls.cantrip.parts import (
    LIGHT,
    ORIGIN_ROW,
    THETA,
    TILT,
    VIEW,
    BooleanArray,
    FloatArray,
    GlyphArray,
    IntegerArray,
    Part,
    Pose,
    Surface,
    radians_of,
    rotation_y,
    shade_level,
)

# The depth of a pixel no part covers (far behind everything)
FAR_DEPTH = -1e9
# The part number of a pixel no part covers
NO_PART = -1
# The smallest length a normal is divided by (so a zero normal stays finite)
MINIMUM_NORMAL_LENGTH = 1e-9
# The screen column of the body-local origin
ORIGIN_COLUMN = 16.0


def part_index_at(identity: IntegerArray, canvas: Canvas, *, column: int, row: int) -> int:
    """Return the index of the part a cast found at a pixel.

    Returns:
        The part's index, or ``NO_PART`` for a pixel off the canvas or one no part covers.

    """
    if not canvas.contains(x=column, y=row):
        return NO_PART
    return int(identity[row - canvas.low_y][column - canvas.low_x])


class PartHit(BaseModel):
    """Where a ray-cast part is in front of what was drawn so far."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    win: BooleanArray  # pixels where this part is the nearest so far
    depth: FloatArray
    unit: FloatArray
    world_normal: FloatArray
    local_point: FloatArray


class Traced(BaseModel):
    """What the ray cast found at every pixel (buffers the cast fills in place)."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    identity: IntegerArray  # index of the nearest part, or NO_PART
    world_normal: FloatArray
    local_normal: FloatArray
    local_point: FloatArray
    unit_coordinates: FloatArray


class Renderer:
    """Casts a pose's parts onto the canvas, and projects 3D points onto it."""

    def __init__(self, pose: Pose) -> None:
        """Set up the camera turn and the body's translation for a pose."""
        self.pose = pose
        self.theta = radians_of(THETA[pose.direction])
        self.translation = np.array([pose.body_offset_x, pose.body_offset_y, 0.0])
        self.turn = rotation_y(self.theta)

    def project(self, point: FloatArray) -> tuple[float, float]:
        """Project an owl-local point onto the screen.

        Returns:
            The (column, row) it lands on, fractional.

        """
        world = self.turn @ point + self.translation
        column = world[0] + ORIGIN_COLUMN
        row = -world[1] * math.cos(TILT) + world[2] * math.sin(TILT) + ORIGIN_ROW
        return column, row

    def facing(self, normal: FloatArray) -> float:
        """Return how directly an owl-local surface normal faces the camera.

        Returns:
            Positive toward the camera, negative away from it.

        """
        return float((self.turn @ normal) @ VIEW)

    def _hit(self, part: Part, *, origin: FloatArray, depth: FloatArray) -> PartHit | None:
        """Intersect every pixel's ray with one part.

        Returns:
            Where the part is nearest, or None when it wins no pixel.

        """
        inverse_radii = 1.0 / part.radii
        matrix = np.diag(inverse_radii) @ part.rotation.T @ self.turn.T
        world_center = self.translation + self.turn @ part.center
        offset = (origin - world_center) @ matrix.T
        direction = matrix @ VIEW
        quadratic_a = direction @ direction
        quadratic_b = offset @ direction
        quadratic_c = (offset * offset).sum(axis=1) - 1.0
        discriminant = quadratic_b * quadratic_b - quadratic_a * quadratic_c
        hit = discriminant > 0
        distance = np.where(
            hit,
            (-quadratic_b + np.sqrt(np.where(hit, discriminant, 0))) / quadratic_a,
            FAR_DEPTH,
        )
        win = hit & (distance > depth)
        if not win.any():
            return None
        unit = offset + distance[:, None] * direction
        normal = (unit * inverse_radii) @ (part.rotation.T @ self.turn.T)
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), MINIMUM_NORMAL_LENGTH)
        point = (origin + distance[:, None] * VIEW - self.translation) @ self.turn
        return PartHit(win=win, depth=distance, unit=unit, world_normal=normal, local_point=point)

    def _trace(self, parts: list[Part], *, canvas: Canvas) -> Traced:
        """Find the nearest part at every pixel of the canvas.

        Returns:
            Per pixel, the nearest part and the surface point there.

        """
        low_x, high_x, low_y, high_y = canvas.bounds()
        pixel_count = (high_x - low_x) * (high_y - low_y)
        columns, rows = np.meshgrid(np.arange(low_x, high_x), np.arange(low_y, high_y))
        screen_x = (columns.ravel() + 0.5) - ORIGIN_COLUMN
        screen_y = (rows.ravel() + 0.5) - ORIGIN_ROW
        origin = np.stack([screen_x, -screen_y * math.cos(TILT), screen_y * math.sin(TILT)], axis=1)
        depth = np.full(pixel_count, FAR_DEPTH)
        traced = Traced(
            identity=np.full(pixel_count, NO_PART),
            world_normal=np.zeros((pixel_count, 3)),
            local_normal=np.zeros((pixel_count, 3)),
            local_point=np.zeros((pixel_count, 3)),
            unit_coordinates=np.zeros((pixel_count, 3)),
        )
        for index, part in enumerate(parts):
            hit = self._hit(part, origin=origin, depth=depth)
            if hit is None:
                continue
            win = hit.win
            depth[win] = hit.depth[win]
            traced.identity[win] = index
            traced.world_normal[win] = hit.world_normal[win]
            traced.local_normal[win] = hit.world_normal[win] @ self.turn
            traced.local_point[win] = hit.local_point[win]
            traced.unit_coordinates[win] = hit.unit[win]
        return traced

    def cast(self, parts: list[Part], *, canvas: Canvas) -> tuple[GlyphArray, IntegerArray]:
        """Ray-cast the parts and paint each pixel with its nearest part's material.

        Returns:
            The glyphs over the canvas's bounds (the transparency key where nothing is) and, per
            pixel, the index of the part that is there (-1 for none). Row ``y`` and column ``x``
            are at ``[y - canvas.low_y][x - canvas.low_x]``; ``part_index_at`` reads them.

        """
        traced = self._trace(parts, canvas=canvas)
        pixel_count = len(traced.identity)
        level = shade_level(traced.world_normal @ LIGHT)
        glyphs = np.full(pixel_count, KEY, dtype='U1')
        for index, part in enumerate(parts):
            mask = traced.identity == index
            if mask.any():
                glyphs[mask] = part.material(
                    Surface(
                        point=traced.local_point[mask],
                        normal=traced.local_normal[mask],
                        unit=traced.unit_coordinates[mask],
                        level=level[mask],
                    )
                )
        low_x, high_x, low_y, high_y = canvas.bounds()
        shape = (high_y - low_y, high_x - low_x)
        return glyphs.reshape(shape), traced.identity.reshape(shape)
