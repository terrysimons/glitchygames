"""The owls' shared wing geometry: where a spread wing's feathers fall, seen in 3D or from the side.

A spread wing is drawn one of two ways. Seen from the front or back it is a sheet in 3D, from the
shoulder to the tip, swept along the facing direction (``spread_wing_edges`` and
``spread_wing_samples``). Seen from the side, where that sheet would collapse into a thin line, it
is a lever in the screen plane that pivots at the shoulder (``side_wing_shape`` and
``side_wing_samples``); the far wing is a little higher, shorter and darker. Both end in a
sawtooth trailing edge of ``WING_FEATHERS`` feathers. These give only where the wing is; each owl
picks its own glyphs for it (its wing ramp and feather tips), so its look stays its own.

These were byte-identical copies in up to 16 owls (Hertz's wings, copied); an owl whose wing
differs keeps its own.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import BaseModel, ConfigDict

from mascot_demo_art.drawing.geometry import Point, Vector, moved_along, point_between

if TYPE_CHECKING:
    from collections.abc import Iterator

# Wing glyph bands across the chord (from the leading edge)
WING_MIDDLE_BAND: Final = 0.45
WING_TRAILING_BAND: Final = 0.78
SIDE_WING_LEADING_BAND: Final = 0.14
# The feathers along the span, each ending in a point toward the wing tip
WING_FEATHERS: Final = 4
# The sawtooth edge ends at this fraction of the span; past it the edge is flat
SPREAD_WING_SAWTOOTH_END: Final = 0.96
SIDE_WING_SAWTOOTH_END: Final = 0.95
# Seen this nearly head-on (|sin yaw| below it), both side wings count as near
HEAD_ON_VIEW: Final = 0.3


class WingPose(Protocol):
    """The fields of an owl's pose that place its spread wings (every owl's ``Pose`` has them)."""

    @property
    def wing_angle(self) -> float:
        """Degrees: 90 points the wing straight up, 0 straight out (back, seen from the side)."""
        ...

    @property
    def wing_span(self) -> float:
        """The wing's length from the shoulder to the tip, in pixels."""
        ...

    @property
    def wing_chord(self) -> float:
        """The wing's width from the leading to the trailing edge, in pixels."""
        ...

    @property
    def wing_sweep(self) -> float:
        """How far the tip sweeps along the facing direction, in pixels."""
        ...


class WingEdges(BaseModel):
    """A spread wing's four corners in unit-sphere space: leading and trailing, root and tip."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    leading_root: Vector
    trailing_root: Vector
    leading_tip: Vector
    trailing_tip: Vector


def spread_wing_edges(*, yaw: float, pose: WingPose, side: int) -> WingEdges:
    """Return a spread wing's corners: the shoulder to the tip, swept along the facing direction.

    Args:
        yaw: The facing angle, in degrees (0 faces the viewer).
        pose: The pose's wing fields.
        side: -1 for the wing on screen left at yaw 0, 1 for the other.

    Returns:
        The corners.

    """
    radians = math.radians(yaw)
    facing = (math.sin(radians), 0.0, math.cos(radians))
    lateral = (math.cos(radians) * side, 0.0, -math.sin(radians) * side)
    angle = math.radians(pose.wing_angle)
    up = (0.0, 1.0, 0.0)
    span, chord = pose.wing_span, pose.wing_chord
    shoulder = (
        lateral[0] * 4.0 + up[0] * 2.4,
        lateral[1] * 4.0 + up[1] * 2.4,
        lateral[2] * 4.0 + up[2] * 2.4,
    )
    tip_direction = (
        lateral[0] * math.cos(angle) + up[0] * math.sin(angle),
        lateral[1] * math.cos(angle) + up[1] * math.sin(angle),
        lateral[2] * math.cos(angle) + up[2] * math.sin(angle),
    )
    tip = (
        shoulder[0] + tip_direction[0] * span + facing[0] * pose.wing_sweep,
        shoulder[1] + tip_direction[1] * span + facing[1] * pose.wing_sweep,
        shoulder[2] + tip_direction[2] * span + facing[2] * pose.wing_sweep,
    )
    return WingEdges(
        leading_root=moved_along(base=shoulder, direction=facing, distance=1.2),
        trailing_root=moved_along(base=shoulder, direction=facing, distance=-chord),
        leading_tip=moved_along(base=tip, direction=facing, distance=0.4),
        trailing_tip=moved_along(base=tip, direction=facing, distance=-chord * 0.55),
    )


def spread_wing_samples(
    *, yaw: float, pose: WingPose, side: int
) -> Iterator[tuple[Vector, float, float]]:
    """Yield the points of a spread wing's sheet, up to its sawtooth trailing edge.

    Args:
        yaw: The facing angle, in degrees.
        pose: The pose's wing fields.
        side: Which wing, as for ``spread_wing_edges``.

    Yields:
        (point in unit-sphere space, fraction across the chord, the edge's fraction there).

    """
    edges = spread_wing_edges(yaw=yaw, pose=pose, side=side)
    span_steps = max(10, int(pose.wing_span * 3.5))
    chord_steps = max(8, int(pose.wing_chord * 3.5))
    for span_index in range(span_steps + 1):
        span_fraction = span_index / span_steps
        # sawtooth trailing edge: each feather ends in a point toward the wing tip
        edge = (
            0.62 + 0.38 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SPREAD_WING_SAWTOOTH_END
            else 0.5
        )
        lead = point_between(
            start=edges.leading_root, end=edges.leading_tip, fraction=span_fraction
        )
        trail = point_between(
            start=edges.trailing_root, end=edges.trailing_tip, fraction=span_fraction
        )
        for chord_index in range(chord_steps + 1):
            chord_fraction = chord_index / chord_steps
            if chord_fraction <= edge:
                yield (
                    point_between(start=lead, end=trail, fraction=chord_fraction),
                    chord_fraction,
                    edge,
                )


def side_wing_level(*, chord_fraction: float, near: bool) -> int:
    """Return a side wing's ramp level across its chord (one darker on the far wing).

    Args:
        chord_fraction: How far across the chord, from the leading edge (0 to 1).
        near: Whether this is the wing on the viewer's side.

    Returns:
        An index into the owl's four-glyph wing ramp, 0 (darkest) to 3 (lightest).

    """
    if chord_fraction < SIDE_WING_LEADING_BAND:
        level = 3
    elif chord_fraction < WING_MIDDLE_BAND:
        level = 2
    elif chord_fraction < WING_TRAILING_BAND:
        level = 1
    else:
        level = 0
    if not near:
        level = max(0, level - 1)
    return level


class SideWing(BaseModel):
    """A side-view wing in screen space: its root, axis along the span, and chord direction."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    near: bool  # the wing on the viewer's side (the far one is higher, shorter and darker)
    span: float
    chord: float
    axis: Point
    perpendicular: Point
    root: Point


def side_wing_shape(*, yaw: float, pose: WingPose, side: int, center: Point) -> SideWing:
    """Return where a side-view wing sits and which way it points.

    Args:
        yaw: The facing angle, in degrees.
        pose: The pose's wing fields.
        side: Which wing, as for ``spread_wing_edges``.
        center: The body's center on screen.

    Returns:
        The wing.

    """
    sine = math.sin(math.radians(yaw))
    back = -1.0 if sine > 0 else 1.0  # screen x direction away from where the owl faces
    near = -sine * side > 0.0 or abs(sine) < HEAD_ON_VIEW
    angle = math.radians(pose.wing_angle + (0.0 if near else 18.0))
    bias_x, bias_y = back * (math.cos(angle) + 0.4), -math.sin(angle)
    length = math.hypot(bias_x, bias_y)
    axis = (bias_x / length, bias_y / length)
    perpendicular = (axis[1], -axis[0])
    if perpendicular[0] * back + perpendicular[1] * 0.3 < 0.0:
        perpendicular = (-perpendicular[0], -perpendicular[1])
    return SideWing(
        near=near,
        span=pose.wing_span * 1.15 * (1.0 if near else 0.82),
        chord=pose.wing_chord * (1.0 if near else 0.85),
        axis=axis,
        perpendicular=perpendicular,
        root=(
            center[0] + back * 1.5 + (0.0 if near else back * 0.5),
            center[1] - 2.4 - (0.0 if near else 1.5),
        ),
    )


def side_wing_samples(*, wing: SideWing) -> Iterator[tuple[float, float, float, float]]:
    """Yield the screen points of a side-view wing, up to its sawtooth trailing edge.

    Args:
        wing: The wing, from ``side_wing_shape``.

    Yields:
        (screen x, screen y, fraction across the chord, the edge's fraction there).

    """
    steps_along = max(12, int(wing.span * 4))
    steps_across = max(8, int(wing.chord * 4))
    for along_index in range(steps_along + 1):
        span_fraction = along_index / steps_along
        edge = (
            0.6 + 0.4 * ((span_fraction * WING_FEATHERS) % 1.0)
            if span_fraction < SIDE_WING_SAWTOOTH_END
            else 0.45
        )
        width = wing.chord * (1.0 - 0.4 * span_fraction)
        for across_index in range(steps_across + 1):
            chord_fraction = across_index / steps_across
            if chord_fraction > edge:
                continue
            x = (
                wing.root[0]
                + wing.axis[0] * wing.span * span_fraction
                + wing.perpendicular[0] * width * (chord_fraction - 0.25)
            )
            y = (
                wing.root[1]
                + wing.axis[1] * wing.span * span_fraction
                + wing.perpendicular[1] * width * (chord_fraction - 0.25)
            )
            yield x, y, chord_fraction, edge
