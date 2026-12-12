"""Flight: a body that wanders between targets drawn from a named random stream, inside an area.

The design's 5.2 (plans/2026-11-24-engine-lighting-3-owl-forest.md): "Flight later adds a drift
behavior (a new ``PhysicsBehavior`` steering toward wandering targets, drawn from a named random
stream) and a ``BoundsConstraint`` keeping it in the clearing", written in the demo first and
moved into the engine only when a second user wants it.

- **The behavior** (``WanderBehavior``) steers its body toward a target inside its area
  (``FlightArea``), tuned by its ``WanderSettings``. On arrival (within ``arrival_distance``), or
  after ``longest_seconds_per_target`` on one target, it draws the next from its random stream
  (``glitchygames.randomness.random_stream``, looked up by name at each draw, never kept, as the
  engine's streams require). Each step it wants the cruise speed toward the target, slowing in
  proportion inside ``slowing_distance``, and changes the body's velocity toward that by at most
  ``steering_acceleration`` times the step's seconds: a smooth, unhurried path, never a jump.
- **The bounds** (``FlightArea.bounds_constraint``): the engine's ``BoundsConstraint`` on the same
  area, so a turn that swings past the area's edge is clamped there.

Gameplay, not presentation (the lighting master plan's 5.8b): the body's position places the
sprite, which recordings compare, and the depth sort, so a run and its replay must fly the same
path. They do: the engine records the master seed and a replay sets it again, each stream's seed
is a hash of the master seed and the stream's name, and the step is plain arithmetic of the
stream's draws and the frame's ``dt`` (``+``, ``-``, ``*``, ``/`` and ``math.hypot``, which
CPython computes itself, correctly rounded: no ``pow``, ``exp`` or trigonometry from the
platform's math library), so a path is exact on every machine given the same ``dt`` sequence.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Self

from pydantic import BaseModel, ConfigDict

from glitchygames.physics import BoundsConstraint
from glitchygames.randomness import random_stream

if TYPE_CHECKING:
    from collections.abc import Iterable

    from glitchygames.physics import PhysicsBody


class FlightArea(BaseModel):
    """A rectangle in world pixels: where a body may fly, and where its targets are drawn.

    Attributes:
        left: Its left edge's x.
        top: Its top edge's y.
        right: Its right edge's x (not less than ``left``).
        bottom: Its bottom edge's y (not less than ``top``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    left: float
    top: float
    right: float
    bottom: float

    def contains(self: Self, *, world_x: float, world_y: float) -> bool:
        """Say whether a point is inside the area, its edges included.

        Args:
            world_x: The point's x.
            world_y: The point's y.

        Returns:
            True inside or on an edge.

        """
        return self.left <= world_x <= self.right and self.top <= world_y <= self.bottom

    def bounds_constraint(self: Self) -> BoundsConstraint:
        """Return the engine's constraint keeping a body inside the area.

        Returns:
            A ``BoundsConstraint`` on the area's four edges.

        """
        return BoundsConstraint(
            min_x=self.left, min_y=self.top, max_x=self.right, max_y=self.bottom
        )

    @classmethod
    def bounding(cls, *, areas: Iterable[FlightArea]) -> FlightArea:
        """Return the smallest area holding every one of some areas.

        Args:
            areas: At least one area.

        Returns:
            Their bounding rectangle.

        """
        listed = list(areas)
        return cls(
            left=min(area.left for area in listed),
            top=min(area.top for area in listed),
            right=max(area.right for area in listed),
            bottom=max(area.bottom for area in listed),
        )


class WanderSettings(BaseModel):
    """How a ``WanderBehavior`` flies: its speed, its steering and when it takes a new target.

    Lengths are world pixels, speeds world pixels per second, the acceleration world pixels per
    second squared (the demo gives them in native pixels times the scale).

    Attributes:
        cruise_speed: The speed it wants while far from its target.
        steering_acceleration: The most its velocity changes per second.
        slowing_distance: Within this of the target, the wanted speed falls in proportion.
        arrival_distance: Within this of the target, it has arrived and draws the next.
        longest_seconds_per_target: After this long on one target, it draws the next anyway.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    cruise_speed: float
    steering_acceleration: float
    slowing_distance: float
    arrival_distance: float
    longest_seconds_per_target: float


class WanderBehavior:
    """A ``PhysicsBehavior`` steering its body toward targets drawn inside an area.

    Attributes:
        area: Where its targets are drawn.
        stream_name: The random stream the targets are drawn from.
        settings: Its speed, its steering and when it takes a new target.
        target: The target it is steering toward (None until the first step draws one).
        seconds_on_target: The seconds of steps since the target was drawn.

    """

    def __init__(
        self: Self, *, area: FlightArea, stream_name: str, settings: WanderSettings
    ) -> None:
        """Create the behavior with no target yet; its first step draws one.

        Args:
            area: Where its targets are drawn.
            stream_name: The random stream the targets are drawn from.
            settings: Its speed, its steering and when it takes a new target.

        """
        self.area = area
        self.stream_name = stream_name
        self.settings = settings
        self.target: tuple[float, float] | None = None
        self.seconds_on_target = 0.0

    def draw_target(self: Self) -> tuple[float, float]:
        """Draw the next target: a point inside the area, from the named stream.

        Two draws, x then y, from the stream looked up now (the engine may have made a new one
        since the last draw: a new master seed, a replay).

        Returns:
            The target, which is also kept (``target``); the seconds on it start at 0.

        """
        stream = random_stream(self.stream_name)
        target_x = self.area.left + stream.random() * (self.area.right - self.area.left)
        target_y = self.area.top + stream.random() * (self.area.bottom - self.area.top)
        self.target = (target_x, target_y)
        self.seconds_on_target = 0.0
        return self.target

    def compute_force(self: Self, body: PhysicsBody, dt: float) -> tuple[float, float]:
        """Return the force that steers the body toward its target over this step.

        A step with no time in it changes nothing and draws nothing.

        Args:
            body: The body (its position, velocity and mass).
            dt: The step's seconds.

        Returns:
            The force (world pixels per second squared, times the mass).

        """
        if dt <= 0.0:
            return (0.0, 0.0)
        settings = self.settings
        target = self.target
        if (
            target is None
            or math.hypot(target[0] - body.world_x, target[1] - body.world_y)
            <= settings.arrival_distance
            or self.seconds_on_target >= settings.longest_seconds_per_target
        ):
            target = self.draw_target()
        self.seconds_on_target += dt
        offset_x = target[0] - body.world_x
        offset_y = target[1] - body.world_y
        distance = math.hypot(offset_x, offset_y)
        wanted_speed = settings.cruise_speed * min(1.0, distance / settings.slowing_distance)
        wanted_x = offset_x / distance * wanted_speed if distance > 0.0 else 0.0
        wanted_y = offset_y / distance * wanted_speed if distance > 0.0 else 0.0
        change_x = wanted_x - body.velocity_x
        change_y = wanted_y - body.velocity_y
        change = math.hypot(change_x, change_y)
        largest_change = settings.steering_acceleration * dt
        if change > largest_change:
            change_x = change_x / change * largest_change
            change_y = change_y / change * largest_change
        return (change_x / dt * body.mass, change_y / dt * body.mass)
