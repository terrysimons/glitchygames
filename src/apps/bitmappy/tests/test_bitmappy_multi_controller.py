"""Tests for multi-controller manager functionality and coverage."""

import dataclasses

import pytest

from bitmappy.controllers.manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from bitmappy.controllers.selection import ControllerSelection
from bitmappy.indicators.collision import (
    IndicatorShape,
    VisualCollisionManager,
)
from glitchygames import clock
from glitchygames.input.devices import ReplayController, ReplayJoystick
from glitchygames.input.input_devices import ConnectedInputDevice
from glitchygames.sources import advance_frame_clock
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK

MANAGER_LOGGER = 'game.tools.multi_controller_manager'


def connected(descriptor) -> ConnectedInputDevice:
    """Return a device as the engine lists it: a mapped pad with its controller layer.

    The device objects are the engine's replay stand-ins (glitchygames/input/devices.py), which
    answer from the descriptor: a CONTROLLER_KIND descriptor is a mapped pad, anything else a
    joystick with the joystick layer only.

    Returns:
        The device.

    """
    if descriptor.kind == STAND_IN_PAD.kind:
        controller = ReplayController(descriptor=descriptor)
        return ConnectedInputDevice(
            descriptor=descriptor, joystick=controller.as_joystick(), controller=controller
        )
    return ConnectedInputDevice(
        descriptor=descriptor, joystick=ReplayJoystick(descriptor=descriptor), controller=None
    )


def pad(instance_id: int):
    """Return a mapped stand-in pad with this instance id.

    Returns:
        Its descriptor.

    """
    return dataclasses.replace(STAND_IN_PAD, instance_id=instance_id)


def ignore_freed_slot(controller_id: int) -> None:
    """Stand in for the editor's slot clean-up where a test does not check freed slots."""


"""Test suite for multi-controller system.

This module provides comprehensive tests for the multi-controller navigation system,
including controller assignment, selection management, visual collision avoidance,
and integration with the bitmappy tool.
"""


class TestMultiControllerManager:
    """Test cases for MultiControllerManager."""

    def setup_method(self):
        """Set up test fixtures."""
        self.manager = MultiControllerManager()

    def test_initialization(self):
        """Test manager initialization."""
        assert self.manager.controllers == {}
        assert self.manager.assigned_controllers == {}
        assert self.manager.devices_without_a_slot == set()
        assert self.manager.MAX_CONTROLLERS == 4

    def test_controller_colors(self):
        """Test controller color scheme."""
        expected_colors = [
            (255, 0, 0),  # Red
            (0, 255, 0),  # Green
            (0, 0, 255),  # Blue
            (255, 255, 0),  # Yellow
        ]
        assert expected_colors == self.manager.CONTROLLER_COLORS

    def test_scan_for_controllers(self):
        """A scan follows the engine's mapped controllers (Scene.input_devices), opening none."""
        connected_ids = self.manager.scan_for_controllers(
            on_slot_freed=ignore_freed_slot, input_devices=[connected(pad(0))]
        )

        assert connected_ids == [0]
        assert self.manager.controllers[0].controller_id == 0
        assert self.manager.controllers[0].status is ControllerStatus.CONNECTED

    def test_controller_assignment(self):
        """Test controller assignment."""
        # Add a connected controller
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(255, 0, 0),
        )

        # Assign controller
        controller_id = self.manager.assign_controller(0)

        assert controller_id == 0
        assert 0 in self.manager.assigned_controllers
        assert self.manager.controllers[0].status == ControllerStatus.ASSIGNED

    def test_controller_activation(self):
        """Test controller activation."""
        # Add an assigned controller
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.ASSIGNED,
            color=(255, 0, 0),
        )
        self.manager.assigned_controllers[0] = 0

        # Activate controller
        result = self.manager.activate_controller(0)

        assert result is True
        assert self.manager.controllers[0].status == ControllerStatus.ACTIVE

    def test_controller_info_retrieval(self):
        """Test controller info retrieval."""
        # Add a controller
        controller_info = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(255, 0, 0),
        )
        self.manager.controllers[0] = controller_info

        # Test retrieval
        retrieved_info = self.manager.get_controller_info(0)
        assert retrieved_info == controller_info

        # Test non-existent controller
        assert self.manager.get_controller_info(999) is None

    def test_controller_color_retrieval(self):
        """Test controller color retrieval."""
        # Add a controller with color
        controller_info = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(255, 0, 0),
        )
        self.manager.controllers[0] = controller_info

        # Test color retrieval
        color = self.manager.get_controller_color(0)
        assert color == (255, 0, 0)

        # Test non-existent controller
        assert self.manager.get_controller_color(999) is None

    def test_activity_tracking(self):
        """Test controller activity tracking."""
        # Add a controller
        controller_info = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.ACTIVE,
            color=(255, 0, 0),
        )
        self.manager.controllers[0] = controller_info

        # Update activity
        self.manager.update_controller_activity(0)

        # Check that last_activity was updated
        assert self.manager.controllers[0].last_activity is not None

    def test_active_controllers(self):
        """Test active controller retrieval."""
        # Add controllers with different statuses
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.ACTIVE,
            color=(255, 0, 0),
        )
        self.manager.controllers[1] = ControllerInfo(
            controller_id=1,
            instance_id=1,
            status=ControllerStatus.CONNECTED,
            color=(0, 255, 0),
        )

        # Test active controllers
        active_controllers = self.manager.get_active_controllers()
        assert len(active_controllers) == 1
        assert 0 in active_controllers

    def test_cleanup_inactive_controllers(self):
        """Test cleanup of inactive controllers."""
        # Add a controller with old activity
        controller_info = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.ASSIGNED,
            color=(255, 0, 0),
            last_activity=clock.elapsed_seconds() - 10,  # 10 seconds ago
        )
        self.manager.controllers[0] = controller_info
        self.manager.assigned_controllers[0] = 0

        # Cleanup inactive controllers
        self.manager.cleanup_inactive_controllers()

        # Check that controller was deactivated
        assert 0 not in self.manager.assigned_controllers
        assert self.manager.controllers[0].status == ControllerStatus.CONNECTED


class TestControllerSelection:
    """Test cases for ControllerSelection."""

    def setup_method(self):
        """Set up test fixtures."""
        self.controller_selection = ControllerSelection(controller_id=0, instance_id=0)

    def test_initialization(self):
        """Test controller selection initialization."""
        assert self.controller_selection.controller_id == 0
        assert self.controller_selection.instance_id == 0
        assert not self.controller_selection.get_animation()
        assert self.controller_selection.get_frame() == 0
        assert not self.controller_selection.is_active()

    def test_animation_selection(self):
        """Test animation selection."""
        self.controller_selection.set_animation('test_animation')

        assert self.controller_selection.get_animation() == 'test_animation'
        assert len(self.controller_selection.get_navigation_history()) == 1

    def test_frame_selection(self):
        """Test frame selection."""
        self.controller_selection.set_frame(5)

        assert self.controller_selection.get_frame() == 5

    def test_combined_selection(self):
        """Test combined animation and frame selection."""
        self.controller_selection.set_selection('test_animation', 3)

        assert self.controller_selection.get_animation() == 'test_animation'
        assert self.controller_selection.get_frame() == 3

    def test_activation_deactivation(self):
        """Test controller activation and deactivation."""
        # Test activation
        self.controller_selection.activate()
        assert self.controller_selection.is_active()

        # Test deactivation
        self.controller_selection.deactivate()
        assert not self.controller_selection.is_active()

    def test_frame_preservation(self):
        """Test frame preservation when switching animations."""
        # Set initial selection
        self.controller_selection.set_selection('animation1', 3)

        # Switch to new animation with frame preservation
        target_frame = self.controller_selection.preserve_frame_for_animation('animation2', 5)

        # Should preserve frame 3 if it's within range
        assert target_frame == 3

        # Test with frame out of range
        target_frame = self.controller_selection.preserve_frame_for_animation('animation3', 2)

        # Should clamp to available range
        assert target_frame == 1  # 2 - 1 = 1 (last available frame)

    def test_activity_tracking(self):
        """Activity times are elapsed_seconds() readings: the frame clock."""
        self.controller_selection.update_activity()
        first_activity_time = self.controller_selection.state.last_update_time

        advance_frame_clock(seconds=0.25)
        self.controller_selection.update_activity()

        assert self.controller_selection.state.last_update_time - first_activity_time == 0.25

    def test_navigation_history(self):
        """Test navigation history tracking."""
        # Set multiple selections
        self.controller_selection.set_selection('animation1', 0)
        self.controller_selection.set_selection('animation2', 1)
        self.controller_selection.set_selection('animation3', 2)

        # Check history
        history = self.controller_selection.get_navigation_history()
        assert len(history) == 2  # Two transitions

        # Check history content
        assert history[0]['animation'] == 'animation1'
        assert history[0]['frame'] == 0
        assert history[1]['animation'] == 'animation2'
        assert history[1]['frame'] == 1

    def test_state_reset(self):
        """Test state reset."""
        # Set some state
        self.controller_selection.set_selection('test_animation', 5)
        self.controller_selection.activate()

        # Reset to default
        self.controller_selection.reset_to_default()

        # Check reset state
        assert not self.controller_selection.get_animation()
        assert self.controller_selection.get_frame() == 0
        assert not self.controller_selection.is_active()
        assert len(self.controller_selection.get_navigation_history()) == 0

    def test_state_cloning(self):
        """Test state cloning between controllers."""
        # Set up source controller
        self.controller_selection.set_selection('source_animation', 3)
        self.controller_selection.activate()

        # Create target controller
        target_controller = ControllerSelection(controller_id=1, instance_id=1)

        # Clone state
        self.controller_selection.clone_state_to(target_controller)

        # Check cloned state
        assert target_controller.get_animation() == 'source_animation'
        assert target_controller.get_frame() == 3
        assert target_controller.is_active()


class TestVisualCollisionManager:
    """Test cases for VisualCollisionManager."""

    def setup_method(self):
        """Set up test fixtures."""
        self.manager = VisualCollisionManager()

    def test_initialization(self):
        """Test manager initialization."""
        assert self.manager.indicators == {}
        assert self.manager.film_strip_collision_groups == {}
        assert self.manager.position_cache == {}

    def test_add_controller_indicator(self):
        """Test adding controller indicators."""
        indicator = self.manager.add_controller_indicator(
            controller_id=0,
            instance_id=0,
            color=(255, 0, 0),
            position=(100, 100),
        )

        assert indicator.controller_id == 0
        assert indicator.instance_id == 0
        assert indicator.color == (255, 0, 0)
        assert indicator.position == (100, 100)
        assert 0 in self.manager.indicators

    def test_remove_controller_indicator(self):
        """Test removing controller indicators."""
        # Add indicator
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Remove indicator
        self.manager.remove_controller_indicator(0)

        assert 0 not in self.manager.indicators

    def test_update_controller_position(self):
        """Test updating controller position."""
        # Add indicator
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Update position
        self.manager.update_controller_position(0, (200, 200))

        assert self.manager.indicators[0].position == (200, 200)

    def test_collision_avoidance(self):
        """Test collision avoidance for multiple indicators."""
        # Add multiple indicators at same position
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))
        self.manager.add_controller_indicator(1, 1, (0, 255, 0), (100, 100))
        self.manager.add_controller_indicator(2, 2, (0, 0, 255), (100, 100))

        # Check collision groups (uses default LocationType.FILM_STRIP)
        film_strip_groups = self.manager.film_strip_collision_groups
        assert (100, 100) in film_strip_groups
        assert len(film_strip_groups[100, 100]) == 3

        # Check that offsets were applied
        # Controller 0 should have (0, 0) as it's the first at this position
        # Controller 1 should have (-15, -15) offset
        assert self.manager.indicators[0].offset == (0, 0)  # First controller at position
        assert self.manager.indicators[1].offset == (-15, -15)  # Second controller offset
        # The third gets the next pattern, not a cached two-controller layout (BUGS.md #141)
        assert self.manager.indicators[2].offset == (15, -15)

    def test_final_position_calculation(self):
        """Test final position calculation with offsets."""
        # Add indicator with offset
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))
        self.manager.indicators[0].offset = (10, -5)

        # Get final position
        final_pos = self.manager.get_final_position(0)

        assert final_pos == (110, 95)  # (100 + 10, 100 - 5)

    def test_visibility_control(self):
        """Test indicator visibility control."""
        # Add indicator
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Test visibility
        assert self.manager.indicators[0].is_visible is True

        # Hide indicator
        self.manager.set_indicator_visibility(0, visible=False)
        assert self.manager.indicators[0].is_visible is False

    def test_color_customization(self):
        """Test indicator color customization."""
        # Add indicator
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Change color
        self.manager.set_indicator_color(0, (0, 255, 0))

        assert self.manager.indicators[0].color == (0, 255, 0)

    def test_shape_customization(self):
        """Test indicator shape customization."""
        # Add indicator
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Change shape
        self.manager.set_indicator_shape(0, IndicatorShape.CIRCLE)

        assert self.manager.indicators[0].shape == IndicatorShape.CIRCLE

    def test_size_customization(self):
        """Test indicator size customization."""
        # Add indicator
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Change size
        self.manager.set_indicator_size(0, 20)

        assert self.manager.indicators[0].size == 20

    def test_clear_all_indicators(self):
        """Test clearing all indicators."""
        # Add multiple indicators
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))
        self.manager.add_controller_indicator(1, 1, (0, 255, 0), (200, 200))

        # Clear all
        self.manager.clear_all_indicators()

        assert len(self.manager.indicators) == 0
        assert len(self.manager.film_strip_indicators) == 0
        assert len(self.manager.film_strip_collision_groups) == 0
        assert len(self.manager.canvas_collision_groups) == 0
        assert len(self.manager.position_cache) == 0

    def test_optimize_positioning(self):
        """Test positioning optimization."""
        # Add indicators with collisions
        self.manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))
        self.manager.add_controller_indicator(1, 1, (0, 255, 0), (100, 100))

        # Optimize positioning
        self.manager.optimize_positioning()

        # Check that positioning was recalculated
        assert (100, 100) in self.manager.film_strip_collision_groups


class TestMultiControllerIntegration:
    """Integration tests for the multi-controller system."""

    def setup_method(self):
        """Set up test fixtures."""
        self.manager = MultiControllerManager()
        self.visual_manager = VisualCollisionManager()
        self.controller_selections = {}

    def test_full_controller_lifecycle(self):
        """Test complete controller lifecycle from connection to deactivation."""
        # Simulate controller connection
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(255, 0, 0),
        )

        # Assign controller
        controller_id = self.manager.assign_controller(0)
        assert controller_id == 0

        # Create controller selection
        self.controller_selections[0] = ControllerSelection(0, 0)
        self.controller_selections[0].activate()
        self.controller_selections[0].set_selection('test_animation', 0)

        # Activate controller in manager
        self.manager.activate_controller(0)

        # Add visual indicator
        self.visual_manager.add_controller_indicator(0, 0, (255, 0, 0), (100, 100))

        # Verify state
        assert self.manager.is_controller_active(0)
        assert self.controller_selections[0].is_active()
        assert 0 in self.visual_manager.indicators

        # Deactivate controller
        self.controller_selections[0].deactivate()
        self.visual_manager.remove_controller_indicator(0)

        # Verify deactivation
        assert not self.controller_selections[0].is_active()
        assert 0 not in self.visual_manager.indicators

    def test_multiple_controller_collision_avoidance(self):
        """Test collision avoidance with multiple controllers."""
        # Add multiple controllers at same position
        for i in range(4):
            self.visual_manager.add_controller_indicator(
                controller_id=i,
                instance_id=i,
                color=self.manager.CONTROLLER_COLORS[i],
                position=(100, 100),
            )

        # Check collision groups (uses default LocationType.FILM_STRIP)
        film_strip_groups = self.visual_manager.film_strip_collision_groups
        assert (100, 100) in film_strip_groups
        assert len(film_strip_groups[100, 100]) == 4

        # Check that offsets were applied correctly
        # Controller 0 should have (0, 0) as it's the first at this position
        # Controller 1 should have (-15, -15) offset
        assert self.visual_manager.indicators[0].offset == (0, 0)  # First controller at position
        assert self.visual_manager.indicators[1].offset == (-15, -15)  # Second controller offset
        # Each later controller gets the next pattern, not a cached smaller layout (BUGS.md #141)
        assert self.visual_manager.indicators[2].offset == (15, -15)
        assert self.visual_manager.indicators[3].offset == (-15, 15)

    def test_controller_state_preservation(self):
        """Test controller state preservation across operations."""
        # Create controller selection
        controller_selection = ControllerSelection(0, 0)
        controller_selection.activate()
        controller_selection.set_selection('animation1', 3)

        # Simulate navigation
        controller_selection.set_selection('animation2', 1)
        controller_selection.set_selection('animation3', 5)

        # Check navigation history
        history = controller_selection.get_navigation_history()
        assert len(history) == 2
        assert history[0]['animation'] == 'animation1'
        assert history[0]['frame'] == 3
        assert history[1]['animation'] == 'animation2'
        assert history[1]['frame'] == 1

        # Test frame preservation
        target_frame = controller_selection.preserve_frame_for_animation('animation1', 2)
        assert target_frame == 1  # Clamped to available range


if __name__ == '__main__':
    pytest.main([__file__])


class TestTheManagerIsOnePerProcess:
    """Building the manager again (a rebuilt editor) gives the same one, as it was."""

    @staticmethod
    def test_a_second_manager_is_the_first_with_its_controllers(mocker):
        """The second construction neither makes a new manager nor forgets a controller."""
        mocker.patch.object(MultiControllerManager, '_instance', None)
        mocker.patch.object(MultiControllerManager, '_initialized', new=False)
        first = MultiControllerManager()
        first.assigned_controllers[100] = 0

        second = MultiControllerManager()

        assert second is first
        assert second.assigned_controllers == {100: 0}


class TestMultiControllerManagerCleanup:
    """Test cleanup_inactive_controllers method."""

    def setup_method(self):
        """Reset the singleton before each test."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False

    def test_cleanup_inactive_controllers(self):
        """Test that inactive controllers are cleaned up."""
        manager = MultiControllerManager()

        # Manually add a controller with old activity
        from bitmappy.controllers.manager import ControllerInfo

        controller = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
            assigned_time=clock.elapsed_seconds() - 100,
            last_activity=clock.elapsed_seconds() - 100,  # Very old activity
        )
        manager.controllers[100] = controller
        manager.assigned_controllers[100] = 0

        manager.cleanup_inactive_controllers()

        # Controller should be demoted to CONNECTED
        assert manager.controllers[100].status == ControllerStatus.CONNECTED
        assert 100 not in manager.assigned_controllers

    def test_cleanup_does_not_affect_active_controllers(self):
        """Test that recently active controllers are not cleaned up."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        controller = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
            assigned_time=clock.elapsed_seconds(),
            last_activity=clock.elapsed_seconds(),  # Very recent activity
        )
        manager.controllers[100] = controller
        manager.assigned_controllers[100] = 0

        manager.cleanup_inactive_controllers()

        # Controller should remain ACTIVE
        assert manager.controllers[100].status == ControllerStatus.ACTIVE
        assert 100 in manager.assigned_controllers

    def test_cleanup_counts_activity_at_elapsed_zero(self, mocker):
        """Activity read at elapsed 0.0 (a replay's first frame) is activity, not 'never'."""
        manager = MultiControllerManager()
        manager.controllers[100] = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
            assigned_time=0.0,
            last_activity=0.0,
        )
        manager.assigned_controllers[100] = 0
        mocker.patch(
            'glitchygames.clock.elapsed_seconds', return_value=manager.ASSIGNMENT_TIMEOUT + 1.0
        )

        manager.cleanup_inactive_controllers()

        assert manager.controllers[100].status == ControllerStatus.CONNECTED
        assert 100 not in manager.assigned_controllers

    def test_first_scan_runs_when_elapsed_reads_zero(self, mocker):
        """The first scan is not skipped as 'too soon' at elapsed 0.0 (a replay's start)."""
        mocker.patch('glitchygames.clock.elapsed_seconds', return_value=0.0)
        manager = MultiControllerManager()

        assert manager.scan_for_controllers(
            on_slot_freed=ignore_freed_slot, input_devices=[connected(pad(3))]
        ) == [3]


class TestMultiControllerManagerAssignment:
    """Test controller assignment flow."""

    def setup_method(self):
        """Reset the singleton before each test."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False

    def test_assign_controller_unregistered(self):
        """Test assigning an unregistered controller returns None."""
        manager = MultiControllerManager()
        result = manager.assign_controller(999)
        assert result is None

    def test_assign_controller_already_assigned(self):
        """Test assigning an already-assigned controller returns its ID."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        controller = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.CONNECTED,
        )
        manager.controllers[100] = controller

        # Assign once
        first_result = manager.assign_controller(100)
        assert first_result == 0

        # Assign again - should return same ID
        second_result = manager.assign_controller(100)
        assert second_result == 0

    def test_assign_controller_not_connected_status(self):
        """Test assigning a controller not in CONNECTED status returns None."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        controller = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
        )
        manager.controllers[100] = controller

        result = manager.assign_controller(100)
        assert result is None


class TestMultiControllerManagerActivation:
    """Test controller activation."""

    def setup_method(self):
        """Reset the singleton before each test."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False

    def test_activate_unassigned_controller(self):
        """Test activating an unassigned controller returns False."""
        manager = MultiControllerManager()
        result = manager.activate_controller(999)
        assert result is False

    def test_activate_assigned_controller(self):
        """Test activating an assigned controller returns True."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        controller = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.CONNECTED,
        )
        manager.controllers[100] = controller
        manager.assign_controller(100)

        result = manager.activate_controller(100)
        assert result is True
        assert manager.controllers[100].status == ControllerStatus.ACTIVE


class TestMultiControllerManagerQueries:
    """Test query methods."""

    def setup_method(self):
        """Reset the singleton before each test."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False

    def test_get_controller_color_nonexistent(self):
        """Test getting color for nonexistent controller."""
        manager = MultiControllerManager()
        assert manager.get_controller_color(999) is None

    def test_is_controller_active_nonexistent(self):
        """Test checking active status of nonexistent controller."""
        manager = MultiControllerManager()
        assert manager.is_controller_active(999) is False

    def test_update_controller_activity(self):
        """Test updating controller activity timestamp."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        controller = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
            last_activity=0,
        )
        manager.controllers[100] = controller
        # Activity times are elapsed_seconds() readings: the frame clock, a few frames later
        advance_frame_clock(seconds=2.5)

        manager.update_controller_activity(100)

        assert controller.last_activity == 2.5

    def test_get_active_controllers(self):
        """Test getting list of active controllers."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        manager.controllers[100] = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
        )
        manager.controllers[200] = ControllerInfo(
            controller_id=1,
            instance_id=200,
            status=ControllerStatus.CONNECTED,
        )

        active = manager.get_active_controllers()
        assert len(active) == 1
        assert 100 in active

    def test_get_controller_status_summary(self):
        """Test controller status summary."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        manager.controllers[100] = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.ACTIVE,
        )

        summary = manager.get_controller_status_summary()

        assert summary['total_connected'] == 1
        assert 100 in summary['controllers']
        assert summary['controllers'][100]['status'] == 'active'

    def test_assign_color_to_controller(self):
        """Test assigning a color to a controller."""
        manager = MultiControllerManager()

        from bitmappy.controllers.manager import ControllerInfo

        manager.controllers[100] = ControllerInfo(
            controller_id=0,
            instance_id=100,
            status=ControllerStatus.CONNECTED,
            color=(128, 128, 128),
        )

        manager.assign_color_to_controller(0)

        # Color should now be one of the CONTROLLER_COLORS
        assert manager.controllers[100].color in MultiControllerManager.CONTROLLER_COLORS


class TestMultiControllerManagerScanning:
    """Scanning connects new devices, disconnects missing ones and skips unusable ones."""

    @pytest.fixture(autouse=True)
    def fresh_manager(self, mocker):
        """Give each test its own singleton, restoring the shared one afterwards."""
        mocker.patch.object(MultiControllerManager, '_instance', None)

    def test_scan_keeps_known_drops_missing_and_connects_new_controllers(self):
        """A known controller keeps its info, a missing one is removed, a new one connects."""
        manager = MultiControllerManager()
        known_info = ControllerInfo(controller_id=0, instance_id=5, status=ControllerStatus.ACTIVE)
        manager.controllers[5] = known_info
        manager.controllers[7] = ControllerInfo(
            controller_id=1,
            instance_id=7,
            status=ControllerStatus.ASSIGNED,
        )
        manager.assigned_controllers[7] = 1
        freed_slots: list[int] = []

        def slot_freed(controller_id: int) -> None:
            # The editor drops the slot's state before any new controller can take it
            assert 8 not in manager.controllers
            freed_slots.append(controller_id)

        connected_ids = manager.scan_for_controllers(
            on_slot_freed=slot_freed,
            input_devices=[connected(pad(5)), connected(pad(8))],
        )

        assert connected_ids == [5, 8]
        assert manager.controllers[5] is known_info
        # The freed slot 1 is the lowest free slot, so the new controller takes it
        assert manager.controllers[8].controller_id == 1
        assert 7 not in manager.controllers
        assert manager.assigned_controllers == {}
        # Only the gone controller's slot is reported freed, once
        assert freed_slots == [1]

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, 'has no game-controller mapping')
    def test_an_unmapped_joystick_takes_no_slot_and_is_logged_once(self):
        """A joystick with no controller layer takes no slot; the pad behind it takes slot 0."""
        manager = MultiControllerManager()
        devices = [connected(STAND_IN_STICK), connected(STAND_IN_PAD)]

        connected_ids = manager.scan_for_controllers(
            on_slot_freed=ignore_freed_slot, input_devices=devices
        )
        advance_frame_clock(seconds=manager.scan_interval)
        manager.scan_for_controllers(on_slot_freed=ignore_freed_slot, input_devices=devices)

        assert connected_ids == [STAND_IN_PAD.instance_id]
        assert manager.controllers[STAND_IN_PAD.instance_id].controller_id == 0
        assert manager.devices_without_a_slot == {STAND_IN_STICK.instance_id}

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, 'has no game-controller mapping', count=2)
    def test_an_unmapped_joystick_plugged_back_in_is_logged_again(self):
        manager = MultiControllerManager()
        for devices in ([connected(STAND_IN_STICK)], [], [connected(STAND_IN_STICK)]):
            manager.scan_for_controllers(on_slot_freed=ignore_freed_slot, input_devices=devices)
            advance_frame_clock(seconds=manager.scan_interval)

        assert manager.devices_without_a_slot == {STAND_IN_STICK.instance_id}

    @pytest.mark.expected_log('WARNING', MANAGER_LOGGER, 'all 4 controller slots are taken')
    def test_slots_are_0_to_3_in_order_and_a_fifth_controller_takes_none(self):
        """Slots were handed out round robin: a fifth controller shared slot 0 with the first."""
        manager = MultiControllerManager()
        instance_ids = [0, 9, 21, 4000, 77]

        connected_ids = manager.scan_for_controllers(
            on_slot_freed=ignore_freed_slot,
            input_devices=[connected(pad(instance_id)) for instance_id in instance_ids],
        )

        assert connected_ids == instance_ids[:4]
        assert {
            instance_id: info.controller_id for instance_id, info in manager.controllers.items()
        } == {0: 0, 9: 1, 21: 2, 4000: 3}

    def test_a_scan_within_the_interval_reuses_the_known_controllers(self):
        """A second scan less than scan_interval later reads no devices."""
        manager = MultiControllerManager()
        manager.scan_for_controllers(
            on_slot_freed=ignore_freed_slot, input_devices=[connected(pad(5))]
        )
        advance_frame_clock(seconds=manager.scan_interval / 2)

        connected_ids = manager.scan_for_controllers(
            on_slot_freed=ignore_freed_slot, input_devices=[connected(pad(6))]
        )

        assert connected_ids == [5]

    def test_disconnecting_an_unassigned_controller(self):
        """An unassigned controller is removed without touching the assignments."""
        manager = MultiControllerManager()
        manager.controllers[5] = ControllerInfo(
            controller_id=0,
            instance_id=5,
            status=ControllerStatus.CONNECTED,
        )
        manager.assigned_controllers[8] = 2

        manager._handle_controller_disconnect(5)
        manager._handle_controller_disconnect(99)

        assert manager.controllers == {}
        assert manager.assigned_controllers == {8: 2}


class TestMultiControllerManagerInconsistentState:
    """Lookups and updates for instances the manager does not hold."""

    @pytest.fixture(autouse=True)
    def fresh_manager(self, mocker):
        """Give each test its own singleton, restoring the shared one afterwards."""
        mocker.patch.object(MultiControllerManager, '_instance', None)

    def test_activating_an_assignment_without_controller_info_fails(self):
        """An assignment whose controller info is gone cannot be activated."""
        manager = MultiControllerManager()
        manager.assigned_controllers[5] = 0

        assert manager.activate_controller(5) is False

    def test_activity_of_an_unknown_instance_is_ignored(self):
        """Updating an unknown instance's activity creates no controller."""
        manager = MultiControllerManager()

        manager.update_controller_activity(5)

        assert manager.controllers == {}

    def test_get_assigned_controllers_lists_instance_ids(self):
        """The assigned controllers are listed by instance id."""
        manager = MultiControllerManager()
        manager.assigned_controllers[5] = 0
        manager.assigned_controllers[9] = 1

        assert manager.get_assigned_controllers() == [5, 9]
        assert manager.get_controller_id(9) == 1
        assert manager.get_controller_id(6) is None

    def test_cleanup_deactivates_an_inactive_unassigned_controller(self):
        """An idle controller that was never assigned is set back to connected."""
        manager = MultiControllerManager()
        manager.controllers[5] = ControllerInfo(
            controller_id=0,
            instance_id=5,
            status=ControllerStatus.ACTIVE,
            assigned_time=0.0,
            last_activity=0.0,
        )
        advance_frame_clock(seconds=manager.ASSIGNMENT_TIMEOUT + 1.0)

        manager.cleanup_inactive_controllers()

        assert manager.controllers[5].status == ControllerStatus.CONNECTED
        assert manager.controllers[5].assigned_time is None
