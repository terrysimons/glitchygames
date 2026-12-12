"""Multi-Controller System Edge Case Tests.

This module provides specific edge case tests for hotplug scenarios,
navigation boundaries, collision edge cases, and race conditions.
"""

import logging

from bitmappy.controllers.manager import MultiControllerManager
from bitmappy.controllers.selection import ControllerSelection
from bitmappy.indicators.collision import VisualCollisionManager
from glitchygames.checks import required

LOG = logging.getLogger(__name__)

# Controller slots are 0-3 (MAX_CONTROLLERS): an id below them names no controller
NO_SUCH_CONTROLLER = -1


class TestControllerHotplugEdgeCases:
    """Test edge cases for controller hotplug scenarios."""

    def setup_method(self):
        """Set up test fixtures."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False
        self.manager = MultiControllerManager()
        self.visual_manager = VisualCollisionManager()
        self.controller_selections: dict[int, ControllerSelection] = {}

    def test_rapid_hotplug_cycles(self):
        """Test rapid connect/disconnect cycles."""
        # Simulate rapid hotplug cycles
        for cycle in range(50):
            # Connect controller
            self.manager._handle_controller_connect(0)
            controller_id = self.manager.assign_controller(0)

            if controller_id is not None:
                self.controller_selections[controller_id] = ControllerSelection(controller_id, 0)
                self.controller_selections[controller_id].activate()
                self.manager.activate_controller(0)

            # Disconnect controller
            self.manager._handle_controller_disconnect(0)
            if controller_id in self.controller_selections:
                del self.controller_selections[controller_id]

        # System should still be functional
        assert len(self.manager.controllers) == 0
        assert len(self.controller_selections) == 0

    def test_controller_id_reuse(self):
        """A controller that disconnects between selection changes, then reconnects, gets a slot.

        The editor runs one event loop: the disconnect arrives between two selection events,
        never during one (the owner, 2026-11-28: single-threaded).
        """
        self.manager._handle_controller_connect(0)
        controller_id = required(self.manager.assign_controller(0), what='the assigned slot')
        selection = ControllerSelection(controller_id, 0)
        self.controller_selections[controller_id] = selection
        selection.activate()
        self.manager.activate_controller(0)
        selection.set_selection('animation', 0)

        self.manager._handle_controller_disconnect(0)
        selection.set_selection('animation', 1)
        assert 0 not in self.manager.controllers
        assert selection.get_selection() == ('animation', 1)

        self.manager._handle_controller_connect(0)
        assert self.manager.assign_controller(0) is not None
        assert 0 in self.manager.controllers


class TestNavigationBoundaryCases:
    """Test navigation at boundaries and edge conditions."""

    def setup_method(self):
        """Set up test fixtures."""
        self.controller_selection = ControllerSelection(0, 0)
        self.controller_selection.activate()

    def test_navigation_at_frame_boundaries(self):
        """Test navigation at frame 0 and maximum frames."""
        # Test at frame 0
        self.controller_selection.set_selection('animation', 0)
        animation, frame = self.controller_selection.get_selection()
        assert animation == 'animation'
        assert frame == 0

        # Test at high frame number
        self.controller_selection.set_selection('animation', 999)
        animation, frame = self.controller_selection.get_selection()
        assert animation == 'animation'
        assert frame == 999

    def test_rapid_navigation_stress(self):
        """Test rapid navigation that could cause race conditions."""
        # Rapid navigation with many changes
        for i in range(1000):
            self.controller_selection.set_selection(f'animation_{i % 10}', i % 20)

        # Should maintain valid state
        animation, frame = self.controller_selection.get_selection()
        assert animation.startswith('animation_')
        assert 0 <= frame <= 19

        # Navigation history should be reasonable
        history = self.controller_selection.get_navigation_history()
        assert len(history) > 0
        assert len(history) <= 1000  # Should not grow unbounded

    def test_navigation_with_invalid_inputs(self):
        """Test navigation with invalid inputs."""
        # Test with empty animation name
        self.controller_selection.set_selection('', 0)
        animation, frame = self.controller_selection.get_selection()
        assert not animation
        assert frame == 0

        # Test with negative frame
        self.controller_selection.set_selection('animation', -1)
        animation, frame = self.controller_selection.get_selection()
        assert animation == 'animation'
        assert frame == -1  # Should accept negative frames

        # Test with very large frame number
        self.controller_selection.set_selection('animation', 999999)
        animation, frame = self.controller_selection.get_selection()
        assert animation == 'animation'
        assert frame == 999999

    def test_navigation_history_limits(self):
        """Test navigation history with many entries."""
        # Add many navigation entries
        for i in range(10000):
            self.controller_selection.set_selection(f'animation_{i % 100}', i % 50)

        # Get history
        history = self.controller_selection.get_navigation_history()

        # Should have reasonable number of entries
        assert len(history) > 0
        assert len(history) <= 10000

        # Should maintain chronological order
        for i in range(len(history) - 1):
            assert history[i]['timestamp'] <= history[i + 1]['timestamp']  # type: ignore[reportGeneralTypeIssues]

    def test_navigation_from_several_sources_in_turn(self):
        """Selection events from three sources, interleaved as the event loop delivers them."""
        for frame in range(100):
            for source in range(3):
                self.controller_selection.set_selection(f'worker_{source}_animation', frame)

        assert self.controller_selection.get_selection() == ('worker_2_animation', 99)


class TestVisualCollisionEdgeCases:
    """Test edge cases for visual collision management."""

    def setup_method(self):
        """Set up test fixtures."""
        self.visual_manager = VisualCollisionManager()

    def test_extreme_collision_scenarios(self):
        """Test collision avoidance with many controllers at same position."""
        # Add many controllers at exact same position
        for i in range(25):
            self.visual_manager.add_controller_indicator(
                controller_id=i,
                instance_id=i,
                color=(255, 0, 0),
                position=(100, 100),
            )

        # Should handle collision avoidance
        assert (100, 100) in self.visual_manager.film_strip_collision_groups
        assert len(self.visual_manager.film_strip_collision_groups[100, 100]) == 25

        # All indicators should exist
        assert len(self.visual_manager.indicators) == 25

    def test_rapid_position_updates(self):
        """Test many interleaved position updates on the editor's one (main) thread.

        VisualCollisionManager is not thread-safe and does not need to be: the editor
        updates it only from event handling and frame updates on the main thread, so
        this states that contract instead of racing worker threads against it.
        """
        for controller_id in range(10):
            self.visual_manager.add_controller_indicator(
                controller_id=controller_id,
                instance_id=controller_id,
                color=(255, 0, 0),
                position=(controller_id * 10, controller_id * 10),
            )

        final_positions = {}
        for update_round in range(100):
            for controller_id in range(5):
                position = (
                    (controller_id * 10 + update_round) % 200,
                    (controller_id * 10 + update_round) % 200,
                )
                self.visual_manager.update_controller_position(controller_id, position)
                final_positions[controller_id] = position

        assert len(self.visual_manager.indicators) == 10
        for controller_id, position in final_positions.items():
            assert self.visual_manager.indicators[controller_id].position == position
        # Collision groups follow the final positions: controller 0 ended at (99, 99)
        assert self.visual_manager.film_strip_collision_groups[99, 99] == [0]

    def test_collision_with_negative_positions(self):
        """Test collision avoidance with negative positions."""
        # Add indicators at negative positions
        for i in range(5):
            self.visual_manager.add_controller_indicator(
                controller_id=i,
                instance_id=i,
                color=(255, 0, 0),
                position=(-100, -100),
            )

        # Should handle negative positions
        assert (-100, -100) in self.visual_manager.film_strip_collision_groups
        assert len(self.visual_manager.film_strip_collision_groups[-100, -100]) == 5

    def test_collision_with_large_positions(self):
        """Test collision avoidance with very large positions."""
        # Add indicators at large positions
        for i in range(5):
            self.visual_manager.add_controller_indicator(
                controller_id=i,
                instance_id=i,
                color=(255, 0, 0),
                position=(100000, 100000),
            )

        # Should handle large positions
        assert (100000, 100000) in self.visual_manager.film_strip_collision_groups
        assert len(self.visual_manager.film_strip_collision_groups[100000, 100000]) == 5

    def test_rapid_add_remove_indicators(self):
        """Test rapid addition and removal of indicators."""
        # Rapidly add and remove indicators
        for cycle in range(100):
            # Add indicators
            for i in range(5):
                self.visual_manager.add_controller_indicator(
                    controller_id=i,
                    instance_id=i,
                    color=(255, 0, 0),
                    position=(i * 10, i * 10),
                )

            # Remove indicators
            for i in range(5):
                self.visual_manager.remove_controller_indicator(i)

        # Should be clean
        assert len(self.visual_manager.indicators) == 0
        assert len(self.visual_manager.film_strip_collision_groups) == 0


class TestMemoryAndPerformanceEdgeCases:
    """Test memory and performance edge cases."""

    def setup_method(self):
        """Set up test fixtures."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False
        self.manager = MultiControllerManager()
        self.visual_manager = VisualCollisionManager()
        self.controller_selections: dict[int, ControllerSelection] = {}

    def test_memory_usage_with_many_controllers(self, mocker):
        """Test memory usage with many controllers."""
        # Add many controllers
        for i in range(50):
            instance_id = i
            self.manager.controllers[instance_id] = mocker.Mock()
            self.manager.assigned_controllers[instance_id] = i
            self.controller_selections[i] = ControllerSelection(i, instance_id)
            self.controller_selections[i].activate()

            # Add visual indicators
            self.visual_manager.add_controller_indicator(
                controller_id=i,
                instance_id=instance_id,
                color=(255, 0, 0),
                position=(i * 5, i * 5),
            )

        # System should handle this gracefully
        assert len(self.manager.controllers) == 50
        assert len(self.visual_manager.indicators) == 50

    def test_memory_cleanup_under_stress(self, mocker):
        """Test memory cleanup under stress conditions."""
        # Rapidly add and remove controllers
        for cycle in range(100):
            # Add controllers
            for i in range(3):
                instance_id = i + cycle * 3
                self.manager.controllers[instance_id] = mocker.Mock()
                self.manager.assigned_controllers[instance_id] = i

                self.visual_manager.add_controller_indicator(
                    controller_id=i,
                    instance_id=instance_id,
                    color=(255, 0, 0),
                    position=(i * 10, i * 10),
                )

            # Remove controllers
            for i in range(3):
                instance_id = i + cycle * 3
                if instance_id in self.manager.controllers:
                    del self.manager.controllers[instance_id]
                if instance_id in self.manager.assigned_controllers:
                    del self.manager.assigned_controllers[instance_id]

                self.visual_manager.remove_controller_indicator(i)

        # Should be clean
        assert len(self.manager.controllers) == 0
        assert len(self.visual_manager.indicators) == 0

    def test_performance_with_extreme_operations(self, mocker):
        """Test performance with extreme operation counts."""
        # Set up controllers
        for i in range(10):
            instance_id = i
            self.manager.controllers[instance_id] = mocker.Mock()
            self.manager.assigned_controllers[instance_id] = i
            self.controller_selections[i] = ControllerSelection(i, instance_id)
            self.controller_selections[i].activate()

        # Perform many operations (timing lives in test_bitmappy_benchmarks.py)
        # Navigation operations
        for _ in range(1000):
            for i in range(10):
                self.controller_selections[i].set_selection(f'animation_{i}', i % 20)

        # Visual operations
        for _ in range(1000):
            for i in range(10):
                self.visual_manager.update_controller_position(i, (i * 10, i * 10))

        # Every controller ends on its last selection, and no indicator was ever created
        for i in range(10):
            assert self.controller_selections[i].get_selection() == (f'animation_{i}', i % 20)
        assert len(self.visual_manager.indicators) == 0

    def test_operations_from_several_sources_in_turn(self, mocker):
        """Navigation, indicator moves and activity from three sources, one event at a time."""
        # Set up controllers with visual indicators
        for i in range(5):
            instance_id = i
            self.manager.controllers[instance_id] = mocker.Mock()
            self.manager.assigned_controllers[instance_id] = i
            self.controller_selections[i] = ControllerSelection(i, instance_id)
            self.controller_selections[i].activate()
            self.visual_manager.add_controller_indicator(
                controller_id=i,
                instance_id=instance_id,
                color=(255, 0, 0),
                position=(i * 10, i * 10),
            )

        # Three sources' operations, interleaved as the event loop delivers them
        for step in range(100):
            for source in range(3):
                controller_id = source % 5
                self.controller_selections[controller_id].set_selection(
                    f'worker_{source}', step % 10
                )
                self.visual_manager.update_controller_position(
                    controller_id, (source * 10, step * 10)
                )
                self.manager.update_controller_activity(controller_id)

        assert self.controller_selections[2].get_selection() == ('worker_2', 9)
        assert self.visual_manager.indicators[2].position == (20, 990)
        # System should still be functional
        assert len(self.controller_selections) == 5
        assert len(self.visual_manager.indicators) == 5


class TestErrorRecoveryEdgeCases:
    """Test error recovery in edge cases."""

    def setup_method(self):
        """Set up test fixtures."""
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False
        self.manager = MultiControllerManager()
        self.visual_manager = VisualCollisionManager()
        self.controller_selections: dict[int, ControllerSelection] = {}

    def test_operations_with_invalid_controller_ids(self):
        """Test operations with invalid controller IDs."""
        # Test with non-existent controller IDs
        invalid_ids = [999, NO_SUCH_CONTROLLER, 1000]

        for invalid_id in invalid_ids:
            # These should not crash
            assert not self.manager.is_controller_active(invalid_id)
            assert self.manager.get_controller_info(invalid_id) is None
            assert self.visual_manager.get_final_position(invalid_id) == (0, 0)

            # These should handle gracefully
            self.visual_manager.remove_controller_indicator(invalid_id)
            self.visual_manager.update_controller_position(invalid_id, (0, 0))
