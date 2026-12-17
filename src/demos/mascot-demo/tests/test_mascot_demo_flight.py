"""Test the demo's flight (mascot_demo.flight): wandering targets drawn from a named stream.

The spec (plans/2026-11-24-engine-lighting-3-owl-forest.md, 5.2; the brief of 2026-11-25): a
``PhysicsBehavior`` steering its body toward wandering targets drawn from a named random stream,
and a ``BoundsConstraint`` keeping it in its area; speeds in world pixels per second, following
the step's ``dt``. The path is the same for the same seed and differs for another, and the body
never leaves its area.
"""

from __future__ import annotations

import math

import pytest

from glitchygames.physics import BoundsConstraint, PhysicsBehavior, PhysicsBody
from glitchygames.randomness import random_stream, reset_streams
from glitchygames.testing import regressed_seeds
from mascot_demo.flight import FlightArea, WanderBehavior, WanderSettings

AREA = FlightArea(left=100.0, top=50.0, right=400.0, bottom=250.0)
SETTINGS = WanderSettings(
    cruise_speed=120.0,
    steering_acceleration=200.0,
    slowing_distance=90.0,
    arrival_distance=18.0,
    longest_seconds_per_target=6.0,
)
STREAM_NAME = 'mascot_demo.test.wander'
SEED = 20261125
OTHER_SEED = 20261126
STEP_SECONDS = 1 / 60
# Steps of the long runs: a minute at 60 a second
LONG_RUN_STEPS = 3600


def flying_body(*, area: FlightArea = AREA, settings: WanderSettings = SETTINGS) -> PhysicsBody:
    """Return a body at the area's center with the behavior and the area's bounds.

    Returns:
        The body.

    """
    return PhysicsBody(
        world_x=(area.left + area.right) / 2,
        world_y=(area.top + area.bottom) / 2,
        behaviors=[WanderBehavior(area=area, stream_name=STREAM_NAME, settings=settings)],
        constraints=[area.bounds_constraint()],
    )


def path(*, seed: int, steps: int = LONG_RUN_STEPS) -> list[tuple[float, float]]:
    """Return a flying body's positions after each step, its stream seeded from a master seed.

    Returns:
        The positions.

    """
    reset_streams(seed=seed)
    body = flying_body()
    positions = []
    for _ in range(steps):
        body.tick(STEP_SECONDS)
        positions.append((body.world_x, body.world_y))
    return positions


def test_the_behavior_is_a_physics_behavior_and_the_bounds_the_engines_constraint() -> None:
    """It satisfies the engine's protocol; the area's constraint is ``BoundsConstraint`` on it."""
    behavior = WanderBehavior(area=AREA, stream_name=STREAM_NAME, settings=SETTINGS)
    constraint = AREA.bounds_constraint()

    assert isinstance(behavior, PhysicsBehavior)
    assert isinstance(constraint, BoundsConstraint)
    assert (constraint.min_x, constraint.min_y, constraint.max_x, constraint.max_y) == (
        AREA.left,
        AREA.top,
        AREA.right,
        AREA.bottom,
    )


def test_the_path_is_the_same_for_the_same_seed_and_differs_for_another() -> None:
    """Two runs from one master seed fly the same positions exactly; another seed flies others."""
    first = path(seed=SEED)
    again = path(seed=SEED)
    other = path(seed=OTHER_SEED)

    assert first == again
    assert first != other
    # It really flies: it leaves its start by more than a tenth of the area's width
    start = ((AREA.left + AREA.right) / 2, (AREA.top + AREA.bottom) / 2)
    assert max(math.dist(start, position) for position in first) > (AREA.right - AREA.left) / 10


@pytest.mark.parametrize('seed', regressed_seeds.seed_cases(saved=[SEED, OTHER_SEED]))
def test_the_body_never_leaves_its_area_or_exceeds_its_speed(seed: int | str, request) -> None:
    """Over a minute of steps the body stays in its area, never faster than cruise speed.

    The speed bound allows the steering's one step of overshoot (its acceleration times dt). The
    ``random`` case draws a fresh seed each run and names it on failure.
    """
    chosen_seed = regressed_seeds.resolve_seed(
        seed,
        node=request.node,
        saved_in="beside SEED in this test's cases (test_mascot_demo_flight.py)",
        bits=64,
    )
    reset_streams(seed=chosen_seed)
    body = flying_body()

    for _ in range(LONG_RUN_STEPS):
        body.tick(STEP_SECONDS)
        assert AREA.contains(world_x=body.world_x, world_y=body.world_y), chosen_seed
        speed = math.hypot(body.velocity_x, body.velocity_y)
        assert speed <= SETTINGS.cruise_speed + SETTINGS.steering_acceleration * STEP_SECONDS, (
            chosen_seed
        )


def test_without_its_bounds_a_body_may_leave_and_the_constraint_brings_it_back() -> None:
    """The bounds do the keeping: a body started outside the area is clamped onto its edge."""
    body = flying_body()
    body.world_x = AREA.left - 50.0
    body.world_y = AREA.bottom + 50.0

    body.tick(STEP_SECONDS)

    assert (body.world_x, body.world_y) == (AREA.left, AREA.bottom)


def test_the_first_step_draws_a_target_inside_the_area_from_the_named_stream() -> None:
    """The target is two draws of the named stream, x then y, scaled into the area."""
    reset_streams(seed=SEED)
    expected_stream = random_stream(STREAM_NAME)
    state = expected_stream.getstate()
    expected = (
        AREA.left + expected_stream.random() * (AREA.right - AREA.left),
        AREA.top + expected_stream.random() * (AREA.bottom - AREA.top),
    )
    expected_stream.setstate(state)
    body = flying_body()
    behavior = body.get_behavior(WanderBehavior)
    assert behavior is not None
    assert behavior.target is None

    body.tick(STEP_SECONDS)

    assert behavior.target == expected
    assert AREA.contains(world_x=expected[0], world_y=expected[1])


def test_a_step_with_no_time_changes_nothing_and_draws_nothing() -> None:
    """A dt of 0: no force, no target drawn, no seconds counted."""
    body = flying_body()
    behavior = body.get_behavior(WanderBehavior)
    assert behavior is not None

    assert behavior.compute_force(body, 0.0) == (0.0, 0.0)
    assert behavior.target is None
    assert behavior.seconds_on_target == 0.0


def test_steering_changes_velocity_by_at_most_its_acceleration_times_dt() -> None:
    """From rest, one step's velocity change is the acceleration times dt, toward the target."""
    reset_streams(seed=SEED)
    body = flying_body()
    start = (body.world_x, body.world_y)
    behavior = body.get_behavior(WanderBehavior)
    assert behavior is not None

    body.tick(STEP_SECONDS)

    assert behavior.target is not None
    speed = math.hypot(body.velocity_x, body.velocity_y)
    assert speed == pytest.approx(SETTINGS.steering_acceleration * STEP_SECONDS)
    # Straight at the target: the velocity is parallel to the way to it, not away
    toward_x, toward_y = behavior.target[0] - start[0], behavior.target[1] - start[1]
    assert body.velocity_x * toward_y - body.velocity_y * toward_x == pytest.approx(0.0, abs=1e-9)
    assert body.velocity_x * toward_x + body.velocity_y * toward_y > 0.0


def test_a_double_mass_takes_double_the_force_for_the_same_flight() -> None:
    """The force is the velocity change times the mass, so a heavier body flies the same path."""
    light = flying_body()
    heavy = flying_body()
    heavy.mass = 2.0
    light_behavior = light.get_behavior(WanderBehavior)
    heavy_behavior = heavy.get_behavior(WanderBehavior)
    assert light_behavior is not None
    assert heavy_behavior is not None

    # Each draws its first target from the stream as seeded, so both steer toward one target
    reset_streams(seed=SEED)
    light_force = light_behavior.compute_force(light, STEP_SECONDS)
    reset_streams(seed=SEED)
    heavy_force = heavy_behavior.compute_force(heavy, STEP_SECONDS)

    assert light_behavior.target == heavy_behavior.target

    assert heavy_force == pytest.approx((2 * light_force[0], 2 * light_force[1]))


def test_near_its_target_the_body_slows_in_proportion() -> None:
    """Within the slowing distance, the wanted speed is the cruise speed times the share left."""
    body = flying_body(settings=SETTINGS.model_copy(update={'steering_acceleration': 1e9}))
    behavior = body.get_behavior(WanderBehavior)
    assert behavior is not None
    behavior.target = (body.world_x + SETTINGS.slowing_distance / 3, body.world_y)

    body.tick(STEP_SECONDS)

    assert body.velocity_x == pytest.approx(SETTINGS.cruise_speed / 3)
    assert body.velocity_y == pytest.approx(0.0)


def test_arriving_draws_the_next_target() -> None:
    """Within the arrival distance of its target, the next step draws a new one."""
    reset_streams(seed=SEED)
    body = flying_body()
    behavior = body.get_behavior(WanderBehavior)
    assert behavior is not None
    arrived = (body.world_x + SETTINGS.arrival_distance / 2, body.world_y)
    behavior.target = arrived
    behavior.seconds_on_target = 1.0

    body.tick(STEP_SECONDS)

    assert behavior.target != arrived
    assert behavior.seconds_on_target == STEP_SECONDS


def test_a_target_held_too_long_is_replaced() -> None:
    """After the longest seconds on one target, the next step draws another, arrived or not."""
    reset_streams(seed=SEED)
    body = flying_body()
    behavior = body.get_behavior(WanderBehavior)
    assert behavior is not None
    far = (AREA.right, AREA.bottom)
    behavior.target = far
    behavior.seconds_on_target = SETTINGS.longest_seconds_per_target

    body.tick(STEP_SECONDS)

    assert behavior.target != far


def test_an_area_of_one_point_holds_the_body_on_it() -> None:
    """Every target of a point area is the point: on it, the body wants no velocity at all."""
    point = FlightArea(left=200.0, top=100.0, right=200.0, bottom=100.0)
    body = flying_body(area=point)

    for _ in range(10):
        body.tick(STEP_SECONDS)

    assert (body.world_x, body.world_y) == (200.0, 100.0)
    assert (body.velocity_x, body.velocity_y) == (0.0, 0.0)


def test_an_area_contains_its_edges_and_nothing_beyond() -> None:
    """Inside and on each edge: contained; a hair outside any edge: not."""
    assert AREA.contains(world_x=AREA.left, world_y=AREA.top)
    assert AREA.contains(world_x=AREA.right, world_y=AREA.bottom)
    assert AREA.contains(world_x=250.0, world_y=150.0)
    for world_x, world_y in (
        (AREA.left - 0.01, 150.0),
        (AREA.right + 0.01, 150.0),
        (250.0, AREA.top - 0.01),
        (250.0, AREA.bottom + 0.01),
    ):
        assert not AREA.contains(world_x=world_x, world_y=world_y)


def test_the_bounding_area_holds_every_area() -> None:
    """The bounding rectangle of several areas is their smallest common box."""
    other = FlightArea(left=0.0, top=60.0, right=150.0, bottom=300.0)

    bounding = FlightArea.bounding(areas=[AREA, other])

    assert bounding == FlightArea(left=0.0, top=50.0, right=400.0, bottom=300.0)
    assert FlightArea.bounding(areas=[AREA]) == AREA
