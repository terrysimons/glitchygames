"""The owls' shared geometry: the camera, the light and the vector helpers their drawing uses.

Every owl drawn as shaded ellipsoids sees the world through one camera, pitched
``CAMERA_PITCH`` down, and is lit by one light from the upper left (``LIGHT``, with Lambert
shading: ``AMBIENT + DIFFUSE * lambert`` as a fraction of a ramp). World space is a unit sphere
around a body part's center: x right, y up, z toward the viewer; view space is the same after the
camera's pitch. Screen space is pixels: x right, y down, pixel centers at half coordinates.

These were byte-identical copies in up to 22 owls (first drawn for Nixie, then copied); an owl
whose camera, light or helper differs keeps its own.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Iterator

type Cell = tuple[int, int]
type Point = tuple[float, float]
type Vector = tuple[float, float, float]

# The camera looks down at the owls by this angle
CAMERA_PITCH: Final = math.radians(20.0)
_LIGHT_DIRECTION: Final = (-0.5, 0.6, 0.62)
_LIGHT_LENGTH: Final = math.sqrt(sum(component * component for component in _LIGHT_DIRECTION))
# The light, a unit vector in view space toward the upper left and the viewer
LIGHT: Final[Vector] = (
    _LIGHT_DIRECTION[0] / _LIGHT_LENGTH,
    _LIGHT_DIRECTION[1] / _LIGHT_LENGTH,
    _LIGHT_DIRECTION[2] / _LIGHT_LENGTH,
)
# Lambert shading: brightness = AMBIENT + DIFFUSE * lambert, as a fraction of the ramp
AMBIENT: Final = 0.08
DIFFUSE: Final = 0.8


class Head(BaseModel):
    """Where the head is drawn: its yaw (turned toward the viewer) and its center on screen."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    yaw: float
    center: Point


def direction_vector(*, azimuth_degrees: float, elevation_degrees: float) -> Vector:
    """World unit vector. Azimuth 0 points at the viewer, +90 to screen right; y is up.

    Args:
        azimuth_degrees: Degrees around the vertical: 0 toward the viewer, +90 to screen right.
        elevation_degrees: Degrees above the horizontal.

    Returns:
        The vector.

    """
    azimuth = math.radians(azimuth_degrees)
    elevation = math.radians(elevation_degrees)
    return (
        math.sin(azimuth) * math.cos(elevation),
        math.sin(elevation),
        math.cos(azimuth) * math.cos(elevation),
    )


def world_to_view(*, vector: Vector) -> Vector:
    """Apply the camera pitch (looking down). Returns (right, up, toward-viewer) in view space.

    Args:
        vector: A world-space vector (x right, y up, z toward the viewer).

    Returns:
        The vector in view space.

    """
    x, y, z = vector
    return (
        x,
        y * math.cos(CAMERA_PITCH) - z * math.sin(CAMERA_PITCH),
        y * math.sin(CAMERA_PITCH) + z * math.cos(CAMERA_PITCH),
    )


def view_to_world(*, vector: Vector) -> Vector:
    """Undo the camera pitch: a view-space vector back in world space.

    Args:
        vector: A view-space vector.

    Returns:
        The vector in world space.

    """
    x, y, z = vector
    return (
        x,
        y * math.cos(CAMERA_PITCH) + z * math.sin(CAMERA_PITCH),
        -y * math.sin(CAMERA_PITCH) + z * math.cos(CAMERA_PITCH),
    )


def dot(*, first: Vector, second: Vector) -> float:
    """Return the dot product of two vectors.

    Args:
        first: One vector.
        second: The other.

    Returns:
        The dot product.

    """
    return sum(
        first_component * second_component
        for first_component, second_component in zip(first, second, strict=True)
    )


def shade(*, ramp: str, normal_view: Vector, shift: int = 0) -> str:
    """Pick a ramp glyph for a surface's view-space normal, lit by ``LIGHT``.

    Args:
        ramp: Glyphs from dark to light.
        normal_view: The surface's unit normal in view space.
        shift: Steps to move the pick along the ramp (negative: darker).

    Returns:
        The glyph.

    """
    lambert = max(0.0, dot(first=normal_view, second=LIGHT))
    index = min(len(ramp) - 1, max(0, int((AMBIENT + DIFFUSE * lambert) * len(ramp)) + shift))
    return ramp[index]


def ellipsoid_pixels(
    *, center: Point, radius_x: float, radius_y: float
) -> Iterator[tuple[int, int, Vector]]:
    """Yield (x, y, view-space normal) for each pixel of an ellipsoid seen from the front.

    Args:
        center: The center on screen.
        radius_x: The horizontal radius, in pixels.
        radius_y: The vertical radius, in pixels.

    Yields:
        Each pixel and its normal.

    """
    center_x, center_y = center
    for y in range(math.floor(center_y - radius_y), math.ceil(center_y + radius_y) + 1):
        for x in range(math.floor(center_x - radius_x), math.ceil(center_x + radius_x) + 1):
            across = (x + 0.5 - center_x) / radius_x
            upward = (center_y - (y + 0.5)) / radius_y
            squared = across * across + upward * upward
            if squared <= 1.0:
                yield x, y, (across, upward, math.sqrt(1.0 - squared))


def project(*, point: Vector, center: Point, radius_x: float, radius_y: float) -> Vector:
    """World point (unit-sphere space) to screen (x, y) plus view depth.

    Args:
        point: The point, in unit-sphere world space.
        center: The sphere's center on screen.
        radius_x: Its horizontal radius, in pixels.
        radius_y: Its vertical radius, in pixels.

    Returns:
        (screen x, screen y, depth toward the viewer).

    """
    center_x, center_y = center
    view_x, view_y, view_z = world_to_view(vector=point)
    return center_x + view_x * radius_x, center_y - view_y * radius_y, view_z


def angle_difference(*, angle: float, reference: float) -> float:
    """Return ``angle - reference`` in degrees, wrapped to -180..180.

    Args:
        angle: An angle, in degrees.
        reference: The angle to measure from, in degrees.

    Returns:
        The difference.

    """
    return (angle - reference + 180.0) % 360.0 - 180.0


def to_cell(*, x: float, y: float) -> Cell:
    """Return the pixel holding a screen point (pixel centers sit at half coordinates).

    Args:
        x: The screen x.
        y: The screen y.

    Returns:
        The pixel.

    """
    return round(x - 0.5), round(y - 0.5)


def surface_angles(*, world: Vector) -> tuple[float, float]:
    """Return a world-space surface normal's azimuth and elevation, in degrees.

    Args:
        world: The unit normal, in world space.

    Returns:
        (azimuth, elevation).

    """
    azimuth = math.degrees(math.atan2(world[0], world[2]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, world[1]))))
    return azimuth, elevation


def moved_along(*, base: Vector, direction: Vector, distance: float) -> Vector:
    """Return ``base`` moved ``distance`` along ``direction``.

    Args:
        base: The point to move.
        direction: The direction to move it in.
        distance: How far, in units of ``direction``.

    Returns:
        The moved point.

    """
    return (
        base[0] + direction[0] * distance,
        base[1] + direction[1] * distance,
        base[2] + direction[2] * distance,
    )


def point_between(*, start: Vector, end: Vector, fraction: float) -> Vector:
    """Return the point a fraction of the way from ``start`` to ``end``.

    Args:
        start: The point at fraction 0.
        end: The point at fraction 1.
        fraction: How far from ``start`` to ``end``.

    Returns:
        The point.

    """
    return (
        start[0] + (end[0] - start[0]) * fraction,
        start[1] + (end[1] - start[1]) * fraction,
        start[2] + (end[2] - start[2]) * fraction,
    )
