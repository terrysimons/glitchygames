"""Tests for PhysicsBody, behaviors, constraints, and protocols."""

import inspect
from typing import cast

import pytest

from glitchygames.checks import required
from glitchygames.physics import (
    AccelerationBehavior,
    BoundsConstraint,
    FrictionBehavior,
    GravityBehavior,
    GroundConstraint,
    HasFacing,
    HasGroundState,
    HasVelocity,
    PhysicsBody,
)
from glitchygames.physics import behaviors as physics_behaviors
from glitchygames.physics.behaviors import REFERENCE_FRAMES_PER_SECOND

# --- PhysicsBody core ---


class TestPhysicsBodyTick:
    """Core physics integration: force → acceleration → velocity → position."""

    def test_no_behaviors_no_movement(self):
        """Body with no behaviors stays still."""
        body = PhysicsBody(world_x=100.0, world_y=200.0)
        body.tick(dt=1.0 / 60.0)
        assert body.world_x == pytest.approx(100.0)
        assert body.world_y == pytest.approx(200.0)

    def test_velocity_integrates_position(self):
        """Velocity moves the body each tick."""
        body = PhysicsBody(world_x=0.0, world_y=0.0)
        body.velocity_x = 60.0  # 60 pixels/sec
        body.tick(dt=1.0)  # 1 second
        assert body.world_x == pytest.approx(60.0)

    def test_facing_direction_from_velocity(self):
        """Facing direction tracks velocity sign."""
        body = PhysicsBody()
        body.velocity_x = 100.0
        body.tick(dt=0.016)
        assert body.facing_right is True

        body.velocity_x = -100.0
        body.tick(dt=0.016)
        assert body.facing_right is False

    def test_zero_mass_no_crash(self):
        """Zero-mass body doesn't crash (no division by zero)."""
        body = PhysicsBody(mass=0.0)
        body.add_behavior(GravityBehavior())
        body.tick(dt=0.016)  # Should not raise


# --- GravityBehavior ---


class TestGravityBehavior:
    """Downward force with terminal velocity cap."""

    def test_gravity_accelerates_downward(self):
        """Gravity increases downward velocity."""
        body = PhysicsBody()
        body.add_behavior(GravityBehavior(strength=1200.0))
        body.tick(dt=1.0 / 60.0)
        assert body.velocity_y > 0.0  # Positive Y = down in pygame

    def test_terminal_velocity_cap(self):
        """Velocity doesn't exceed terminal velocity."""
        body = PhysicsBody()
        body.add_behavior(
            GravityBehavior(
                strength=1200.0,
                terminal_velocity=800.0,
            )
        )
        # Run for many frames to reach terminal velocity
        for _ in range(600):
            body.tick(dt=1.0 / 60.0)
        assert body.velocity_y <= 800.0 + 0.1  # Small tolerance

    def test_step_that_would_overshoot_lands_exactly_on_terminal_velocity(self):
        """A step that would pass terminal velocity is scaled to reach it exactly."""
        body = PhysicsBody()
        body.add_behavior(GravityBehavior(strength=1200.0, terminal_velocity=800.0))
        body.velocity_y = 790.0  # One 1/60 s step of full gravity would reach 810
        body.tick(dt=1.0 / 60.0)
        assert body.velocity_y == pytest.approx(800.0)

    def test_no_terminal_velocity(self):
        """With terminal_velocity=0, speed is uncapped."""
        body = PhysicsBody()
        body.add_behavior(
            GravityBehavior(
                strength=1200.0,
                terminal_velocity=0.0,
            )
        )
        for _ in range(600):
            body.tick(dt=1.0 / 60.0)
        assert body.velocity_y > 800.0  # Exceeds what would be the cap


# --- AccelerationBehavior ---


class TestAccelerationBehavior:
    """Smooth horizontal acceleration/deceleration."""

    def test_accelerates_to_target(self):
        """Velocity ramps toward target over time."""
        body = PhysicsBody()
        accel = AccelerationBehavior(
            acceleration=1600.0,
            deceleration=1200.0,
        )
        accel.target_velocity_x = 200.0
        body.add_behavior(accel)

        for _ in range(60):
            body.tick(dt=1.0 / 60.0)
        assert body.velocity_x == pytest.approx(200.0, abs=1.0)

    def test_decelerates_to_zero(self):
        """Velocity decelerates to zero when target is zero."""
        body = PhysicsBody()
        body.velocity_x = 200.0
        accel = AccelerationBehavior(
            acceleration=1600.0,
            deceleration=1200.0,
        )
        accel.target_velocity_x = 0.0
        body.add_behavior(accel)

        for _ in range(60):
            body.tick(dt=1.0 / 60.0)
        assert body.velocity_x == pytest.approx(0.0, abs=1.0)

    def test_direction_change(self):
        """Can accelerate in the opposite direction."""
        body = PhysicsBody()
        body.velocity_x = 200.0
        accel = AccelerationBehavior(acceleration=1600.0)
        accel.target_velocity_x = -200.0
        body.add_behavior(accel)

        for _ in range(120):
            body.tick(dt=1.0 / 60.0)
        assert body.velocity_x < 0.0


# --- FrictionBehavior ---


class TestFrictionBehavior:
    """Velocity damping."""

    def test_friction_slows_down(self):
        """Friction reduces velocity over time."""
        body = PhysicsBody()
        body.velocity_x = 100.0
        body.velocity_y = 100.0
        body.add_behavior(FrictionBehavior(coefficient=0.1))

        body.tick(dt=0.016)
        assert body.velocity_x < 100.0
        assert body.velocity_y < 100.0

    def test_zero_friction_no_change(self):
        """Zero friction preserves velocity."""
        body = PhysicsBody()
        body.velocity_x = 100.0
        body.add_behavior(FrictionBehavior(coefficient=0.0))

        body.tick(dt=0.016)
        assert body.velocity_x == pytest.approx(100.0, abs=0.01)

    def test_one_second_of_slide_ends_at_the_same_speed_at_any_frame_rate(self):
        """Gap: friction was only tested at one dt, so its per-update damping went unseen.

        It multiplied velocity by (1 - coefficient) once per update, ignoring dt: one second
        from 100 px/s with coefficient 0.1 ended at 4.2 px/s at 30 Hz, 0.18 at 60 Hz and
        0.0003 at 120 Hz. The same simulated time must end at the same speed, within float
        rounding (a relative 1e-9).
        """
        speeds_after_one_second = {}
        for frames_per_second in (30, 60, 120):
            body = PhysicsBody()
            body.velocity_x = 100.0
            body.velocity_y = -100.0
            body.add_behavior(FrictionBehavior(coefficient=0.1))
            for _ in range(frames_per_second):
                body.tick(dt=1.0 / frames_per_second)
            speeds_after_one_second[frames_per_second] = (body.velocity_x, body.velocity_y)

        reference_x, reference_y = speeds_after_one_second[60]
        for speed_x, speed_y in speeds_after_one_second.values():
            assert speed_x == pytest.approx(reference_x, rel=1e-9)
            assert speed_y == pytest.approx(reference_y, rel=1e-9)

    def test_at_the_reference_rate_one_update_damps_by_the_coefficient(self):
        """At 60 Hz the coefficient keeps today's meaning: one update multiplies by (1 - c).

        So a game tuned at 60 Hz keeps its feel.
        """
        body = PhysicsBody()
        body.velocity_x = 100.0
        body.velocity_y = -40.0
        body.add_behavior(FrictionBehavior(coefficient=0.1))

        body.tick(dt=1.0 / REFERENCE_FRAMES_PER_SECOND)

        assert body.velocity_x == 100.0 * (1.0 - 0.1)
        assert body.velocity_y == -40.0 * (1.0 - 0.1)

    @pytest.mark.parametrize('coefficient', [-0.1, 1.5], ids=['negative', 'above-one'])
    def test_a_coefficient_outside_zero_to_one_is_refused(self, coefficient):
        """Above 1, 1 - coefficient is negative and its power for a fractional dt is complex."""
        with pytest.raises(ValueError, match=r'between 0\.0 and 1\.0'):
            FrictionBehavior(coefficient=coefficient)

    @pytest.mark.parametrize('coefficient', [0.1, 1.0], ids=['partial', 'instant-stop'])
    def test_a_zero_dt_changes_nothing(self, coefficient):
        """No time passed, so no friction applied, even for a coefficient of 1 (instant stop)."""
        body = PhysicsBody()
        body.velocity_x = 100.0
        body.velocity_y = -40.0
        body.add_behavior(FrictionBehavior(coefficient=coefficient))

        body.tick(dt=0.0)

        assert body.velocity_x == 100.0
        assert body.velocity_y == -40.0


# --- BoundsConstraint ---


class TestBoundsConstraint:
    """World boundary clamping."""

    def test_clamp_left(self):
        """Position doesn't go below min_x."""
        body = PhysicsBody(world_x=10.0)
        body.velocity_x = -1000.0
        body.add_constraint(BoundsConstraint(min_x=0.0))
        body.tick(dt=1.0)
        assert body.world_x == 0.0
        assert body.velocity_x == 0.0

    def test_clamp_bottom(self):
        """Position doesn't go below max_y."""
        body = PhysicsBody(world_y=100.0)
        body.velocity_y = 1000.0
        body.add_constraint(BoundsConstraint(max_y=500.0))
        body.tick(dt=1.0)
        assert body.world_y == 500.0
        assert body.velocity_y == 0.0

    def test_no_clamp_when_in_bounds(self):
        """Constraint doesn't affect position when within bounds."""
        body = PhysicsBody(world_x=50.0)
        body.velocity_x = 10.0
        body.add_constraint(BoundsConstraint(min_x=0.0, max_x=100.0))
        body.tick(dt=1.0)
        assert body.world_x == pytest.approx(60.0)

    def test_clamp_top(self):
        """Position doesn't go above min_y; the vertical velocity stops."""
        body = PhysicsBody(world_y=10.0)
        body.velocity_y = -1000.0
        body.add_constraint(BoundsConstraint(min_y=0.0))
        body.tick(dt=1.0)
        assert body.world_y == 0.0
        assert body.velocity_y == 0.0

    def test_clamp_right(self):
        """Position doesn't go past max_x; the horizontal velocity stops."""
        body = PhysicsBody(world_x=90.0)
        body.velocity_x = 1000.0
        body.add_constraint(BoundsConstraint(max_x=100.0))
        body.tick(dt=1.0)
        assert body.world_x == 100.0
        assert body.velocity_x == 0.0


class BodyWithoutGroundState:
    """A body with a position and velocity but no on_ground flag (GroundConstraint allows it)."""

    def __init__(self, world_y: float, velocity_y: float) -> None:
        """Store the vertical position and velocity."""
        self.world_y = world_y
        self.velocity_y = velocity_y


# --- GroundConstraint ---


class TestGroundConstraint:
    """Ground contact detection and snapping."""

    def test_landing_sets_on_ground(self):
        """Falling body snaps to ground and sets on_ground."""
        body = PhysicsBody(world_y=390.0)
        body.velocity_y = 100.0
        body.add_constraint(GroundConstraint(ground_y=400.0, body_height=48.0))
        body.tick(dt=1.0)  # Falls well past ground
        assert body.on_ground is True
        assert body.world_y == pytest.approx(352.0)  # ground_y - body_height
        assert body.velocity_y == 0.0

    def test_airborne_clears_on_ground(self):
        """Body above ground has on_ground=False."""
        body = PhysicsBody(world_y=100.0)
        body.on_ground = True
        body.add_constraint(GroundConstraint(ground_y=400.0, body_height=48.0))
        body.tick(dt=0.016)
        assert body.on_ground is False

    def test_upward_movement_doesnt_snap(self):
        """Body moving upward through ground level isn't snapped."""
        body = PhysicsBody(world_y=360.0)
        body.velocity_y = -500.0  # Moving up
        body.add_constraint(GroundConstraint(ground_y=400.0, body_height=48.0))
        body.tick(dt=0.016)
        # Should NOT snap to ground when moving up
        assert body.velocity_y < 0.0

    def test_body_without_ground_state_is_still_snapped(self):
        """A landing body without on_ground is snapped to the ground and gains no flag."""
        body = BodyWithoutGroundState(world_y=380.0, velocity_y=50.0)

        GroundConstraint(ground_y=400.0, body_height=48.0).apply(
            body=cast('PhysicsBody', body), dt=0.016
        )

        assert body.world_y == pytest.approx(352.0)
        assert body.velocity_y == 0.0
        assert not hasattr(body, 'on_ground')

    def test_airborne_body_without_ground_state_is_untouched(self):
        """An airborne body without on_ground keeps its position and velocity, and gains no flag."""
        body = BodyWithoutGroundState(world_y=100.0, velocity_y=50.0)

        GroundConstraint(ground_y=400.0, body_height=48.0).apply(
            body=cast('PhysicsBody', body), dt=0.016
        )

        assert body.world_y == 100.0
        assert body.velocity_y == 50.0
        assert not hasattr(body, 'on_ground')


# --- Presets ---


class TestPresets:
    """Convenience preset factory methods."""

    def test_platformer_has_gravity(self):
        """Platformer preset includes gravity."""
        body = PhysicsBody.platformer()
        assert body.get_behavior(GravityBehavior) is not None

    def test_platformer_has_acceleration(self):
        """Platformer preset includes acceleration."""
        body = PhysicsBody.platformer()
        assert body.get_behavior(AccelerationBehavior) is not None

    def test_platformer_has_bounds(self):
        """Platformer preset includes left boundary."""
        body = PhysicsBody.platformer()
        bounds = [
            constraint
            for constraint in body.constraints
            if isinstance(constraint, BoundsConstraint)
        ]
        assert len(bounds) == 1

    def test_platformer_has_ground(self):
        """Platformer preset includes ground constraint."""
        body = PhysicsBody.platformer()
        ground = [
            constraint
            for constraint in body.constraints
            if isinstance(constraint, GroundConstraint)
        ]
        assert len(ground) == 1

    def test_top_down_has_friction(self):
        """Top-down preset includes friction."""
        body = PhysicsBody.top_down()
        assert body.get_behavior(FrictionBehavior) is not None

    def test_static_has_no_behaviors(self):
        """Static preset has no behaviors or constraints."""
        body = PhysicsBody.static(world_x=50.0, world_y=100.0)
        assert len(body.behaviors) == 0
        assert len(body.constraints) == 0
        assert body.world_x == 50.0


# --- Protocols ---


class TestProtocols:
    """Verify PhysicsBody satisfies pairwise protocols."""

    def test_has_velocity(self):
        """PhysicsBody satisfies HasVelocity."""
        body = PhysicsBody()
        assert isinstance(body, HasVelocity)

    def test_has_ground_state(self):
        """PhysicsBody satisfies HasGroundState."""
        body = PhysicsBody()
        assert isinstance(body, HasGroundState)

    def test_has_facing(self):
        """PhysicsBody satisfies HasFacing."""
        body = PhysicsBody()
        assert isinstance(body, HasFacing)


# --- Composability ---


class TestComposability:
    """Multiple behaviors compose correctly."""

    def test_gravity_plus_acceleration(self):
        """Platformer: gravity pulls down while acceleration moves right."""
        body = PhysicsBody.platformer(
            gravity=1200.0,
            ground_y=1000.0,
            body_height=48.0,
        )
        accel = required(
            body.get_behavior(AccelerationBehavior), what="the platformer's acceleration"
        )
        accel.target_velocity_x = 200.0

        for _ in range(60):
            body.tick(dt=1.0 / 60.0)

        # Should have moved right and fallen
        assert body.world_x > 0.0
        assert body.world_y > 0.0
        assert body.velocity_x > 0.0
        assert body.velocity_y > 0.0

    def test_platformer_lands_on_ground(self):
        """Platformer falls and lands on ground."""
        body = PhysicsBody.platformer(
            world_y=300.0,
            gravity=1200.0,
            ground_y=400.0,
            body_height=48.0,
        )
        for _ in range(120):
            body.tick(dt=1.0 / 60.0)

        assert body.on_ground is True
        assert body.world_y == pytest.approx(352.0)  # 400 - 48

    def test_platformer_jump(self):
        """Platformer can jump (negative velocity) and land again."""
        body = PhysicsBody.platformer(
            world_y=352.0,
            gravity=1200.0,
            ground_y=400.0,
            body_height=48.0,
        )
        # Start on ground
        body.tick(dt=0.016)
        assert body.on_ground is True

        # Jump
        body.velocity_y = -500.0
        body.on_ground = False

        # Run physics for ~1 second
        for _ in range(60):
            body.tick(dt=1.0 / 60.0)

        # Should have landed again
        assert body.on_ground is True
        assert body.world_y == pytest.approx(352.0)

    def test_get_behavior_returns_none_when_no_behavior_matches(self):
        """Looking up a behavior type the body does not have gives None."""
        body = PhysicsBody()
        body.add_behavior(GravityBehavior())
        assert body.get_behavior(FrictionBehavior) is None

    def test_behavior_context_is_merged_into_animation_context(self):
        """A behavior with get_context adds its variables to the animation context."""

        class DashingBehavior:
            """Behavior that contributes no force, only an animation variable."""

            def compute_force(self, body: PhysicsBody, dt: float) -> tuple[float, float]:
                """Contribute no force.

                Returns:
                    A zero force.

                """
                return (0.0, 0.0)

            def get_context(self, body: PhysicsBody) -> dict[str, object]:
                """Report whether the body is dashing.

                Returns:
                    The extra animation variables.

                """
                return {'is_dashing': abs(body.velocity_x) > 100.0}

        body = PhysicsBody()
        body.add_behavior(DashingBehavior())
        body.velocity_x = 250.0
        context = body.get_animation_context()
        assert context['is_dashing'] is True
        assert context['is_moving'] is True

    def test_add_remove_behavior(self):
        """Behaviors can be added and removed at runtime."""
        body = PhysicsBody()
        gravity = GravityBehavior()
        body.add_behavior(gravity)
        assert len(body.behaviors) == 1

        body.remove_behavior(gravity)
        assert len(body.behaviors) == 0


# --- Frame-rate independence (every behavior) ---


def every_physics_behavior_class() -> list[type]:
    """Return every behavior class glitchygames.physics.behaviors defines (not the protocol).

    Found by inspection, so a behavior added later joins the frame-rate check below unasked.

    Returns:
        The classes, by name.

    """
    return sorted(
        (
            member
            for _, member in inspect.getmembers(physics_behaviors, inspect.isclass)
            if member.__module__ == physics_behaviors.__name__
            and member is not physics_behaviors.PhysicsBehavior
            and callable(getattr(member, 'compute_force', None))
        ),
        key=lambda behavior_class: behavior_class.__name__,
    )


class TestEveryBehaviorIsFrameRateIndependent:
    """The defect class: a behavior that changes velocity per update rather than per second.

    Every behavior, built with its defaults, runs the same simulated half second at 30, 60 and
    120 Hz from the same start; the velocity it leaves must be the same at every rate. Position is
    not compared: explicit integration differs by rate whatever the behaviors do.
    """

    SIMULATED_SECONDS = 0.5
    FRAME_RATES = (30, 60, 120)

    def test_every_known_behavior_is_found(self):
        """The check below inspects the module, so prove it finds the behaviors there today."""
        assert {behavior_class.__name__ for behavior_class in every_physics_behavior_class()} >= {
            'AccelerationBehavior',
            'FrictionBehavior',
            'GravityBehavior',
        }

    @pytest.mark.parametrize(
        'behavior_class',
        every_physics_behavior_class(),
        ids=lambda behavior_class: behavior_class.__name__,
    )
    def test_the_same_simulated_time_leaves_the_same_velocity_at_any_frame_rate(
        self, behavior_class
    ):
        velocities = {}
        for frames_per_second in self.FRAME_RATES:
            body = PhysicsBody()
            # Moving fast enough that no default rate stops the body inside the half second
            body.velocity_x = 1000.0
            body.velocity_y = -50.0
            body.add_behavior(behavior_class())
            for _ in range(round(self.SIMULATED_SECONDS * frames_per_second)):
                body.tick(dt=1.0 / frames_per_second)
            velocities[frames_per_second] = (body.velocity_x, body.velocity_y)

        reference_x, reference_y = velocities[60]
        for velocity_x, velocity_y in velocities.values():
            assert velocity_x == pytest.approx(reference_x, rel=1e-9, abs=1e-9)
            assert velocity_y == pytest.approx(reference_y, rel=1e-9, abs=1e-9)
