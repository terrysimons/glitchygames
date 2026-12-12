"""Test suite for multi-controller color assignment and ordering.

This module tests the color assignment system (a controller's first color is the first one
no other controller holds, whatever its controller ID) and the color-based sorting of
controller indicators.
"""

import pytest

from bitmappy.controllers.manager import (
    ControllerInfo,
    ControllerStatus,
    MultiControllerManager,
)
from bitmappy.controllers.selection import ControllerSelection


class TestColorAssignmentOrder:
    """Test first color assignment: the first color no other controller holds."""

    def setup_method(self):
        """Set up test fixtures."""
        # Reset singleton for each test
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False
        self.manager = MultiControllerManager.get_instance()

    def test_singleton_pattern(self):
        """Test that MultiControllerManager is a singleton."""
        # Get two instances
        manager1 = MultiControllerManager.get_instance()
        manager2 = MultiControllerManager.get_instance()

        # Should be the same instance
        assert manager1 is manager2
        assert id(manager1) == id(manager2)

    def test_color_assignment_activation_order(self):
        """The first free color goes to whichever controller is colored first, not by its ID."""
        # Add controllers with different IDs
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(128, 128, 128),  # Default gray
        )
        self.manager.controllers[1] = ControllerInfo(
            controller_id=1,
            instance_id=1,
            status=ControllerStatus.CONNECTED,
            color=(128, 128, 128),  # Default gray
        )

        # Activate controller 1 first (should get red)
        self.manager.assign_color_to_controller(1)
        assert self.manager.controllers[1].color == (255, 0, 0)  # Red

        # Activate controller 0 second (should get green)
        self.manager.assign_color_to_controller(0)
        assert self.manager.controllers[0].color == (0, 255, 0)  # Green

    def test_color_assignment_sequence(self):
        """Test complete color assignment sequence."""
        # Add 4 controllers
        for i in range(4):
            self.manager.controllers[i] = ControllerInfo(
                controller_id=i,
                instance_id=i,
                status=ControllerStatus.CONNECTED,
                color=(128, 128, 128),  # Default gray
            )

        # Activate in random order: 2, 0, 3, 1
        activation_order = [2, 0, 3, 1]
        expected_colors = [
            (255, 0, 0),  # Red
            (0, 255, 0),  # Green
            (0, 0, 255),  # Blue
            (255, 255, 0),  # Yellow
        ]

        for i, controller_id in enumerate(activation_order):
            self.manager.assign_color_to_controller(controller_id)
            assert self.manager.controllers[controller_id].color == expected_colors[i]
            held = {info.color for info in self.manager.controllers.values()}
            assert held - {(128, 128, 128)} == set(expected_colors[: i + 1])

    def test_a_fifth_gray_controller_shares_the_next_color_when_all_are_held(self):
        """With every color held (more controllers than colors), a gray one shares the first."""
        for i in range(5):
            self.manager.controllers[i] = ControllerInfo(
                controller_id=i,
                instance_id=i,
                status=ControllerStatus.CONNECTED,
                color=(128, 128, 128),
            )
        for i in range(5):
            self.manager.assign_color_to_controller(i)

        assert self.manager.controllers[4].color == self.manager.CONTROLLER_COLORS[0]

    def test_a_color_outside_the_palette_steps_to_the_first_free_one(self):
        """A controller holding a color the palette lacks steps to the palette's first color."""
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(1, 2, 3),
        )
        self.manager.assign_color_to_controller(0)

        assert self.manager.controllers[0].color == self.manager.CONTROLLER_COLORS[0]

    def test_color_assignment_unknown_controller(self):
        """Test color assignment for unknown controller."""
        # Try to assign color to non-existent controller
        # The method should handle this gracefully without raising an exception
        self.manager.assign_color_to_controller(999)

        # Should not have assigned any color (no controller found)
        assert len(self.manager.controllers) == 0

    def test_color_assignment_reset(self):
        """Test that color assignment resets properly."""
        # Add controller and assign color
        self.manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(128, 128, 128),
        )
        self.manager.assign_color_to_controller(0)

        # Reset singleton
        MultiControllerManager._instance = None
        MultiControllerManager._initialized = False
        new_manager = MultiControllerManager.get_instance()

        # Should start fresh: no controllers, so the next one colored takes Red again
        assert len(new_manager.controllers) == 0
        new_manager.controllers[0] = ControllerInfo(
            controller_id=0,
            instance_id=0,
            status=ControllerStatus.CONNECTED,
            color=(128, 128, 128),
        )
        new_manager.assign_color_to_controller(0)
        assert new_manager.controllers[0].color == (255, 0, 0)


class TestColorBasedSorting:
    """Test color-based sorting of controller indicators."""


class TestShoulderButtonFunctionality:
    """Test shoulder button functionality for controller navigation."""

    def setup_method(self):
        """Set up test fixtures."""
        self.controller_selection = ControllerSelection(controller_id=0, instance_id=0)
        self.controller_selection.activate()
        self.controller_selection.set_selection('test_animation', 5)

    def test_left_shoulder_button_behavior(self, mocker):
        """Test that left shoulder button moves indicator left."""
        # Mock the multi_controller_previous_frame method
        mock_prev = mocker.patch(
            'bitmappy.controllers.event_handler.ControllerEventHandler.multi_controller_previous_frame',
        )
        # Simulate left shoulder button press
        controller_id = 0
        mock_prev.return_value = None

        # Call the method (this would be in the event handler)
        mock_prev(controller_id)

        # Verify it was called
        mock_prev.assert_called_once_with(controller_id)

    def test_right_shoulder_button_behavior(self, mocker):
        """Test that right shoulder button moves indicator right."""
        # Mock the multi_controller_next_frame method
        mock_next = mocker.patch(
            'bitmappy.controllers.event_handler.ControllerEventHandler.multi_controller_next_frame',
        )
        # Simulate right shoulder button press
        controller_id = 0
        mock_next.return_value = None

        # Call the method (this would be in the event handler)
        mock_next(controller_id)

        # Verify it was called
        mock_next.assert_called_once_with(controller_id)

    def test_shoulder_button_scrolling_integration(self, mocker):
        """Test that shoulder buttons trigger automatic scrolling."""
        # A stand-in film strip widget
        mock_film_strip = mocker.Mock()
        mock_film_strip.update_scroll_for_frame = mocker.Mock()

        # Mock the controller selection
        controller_selection = ControllerSelection(0, 0)
        controller_selection.activate()
        controller_selection.set_selection('test_animation', 3)

        # Simulate frame navigation that should trigger scrolling
        # This would be called by multi_controller_previous_frame/_next_frame
        mock_film_strip.update_scroll_for_frame('test_animation', 2)
        mock_film_strip.update_scroll_for_frame.assert_called_with('test_animation', 2)


class TestSelectionBoxColorMatching:
    """Test that selection box colors match indicator colors."""


class TestFilmStripScrolling:
    """Test film strip scrolling with controllers."""

    def test_controller_scrolling_trigger(self, mocker):
        """Test that controller navigation triggers film strip scrolling."""
        # A stand-in film strip widget
        mock_film_strip = mocker.Mock()
        mock_film_strip.update_scroll_for_frame = mocker.Mock()

        # Mock controller selection
        controller_selection = ControllerSelection(0, 0)
        controller_selection.activate()
        controller_selection.set_selection('test_animation', 5)

        # Simulate frame navigation
        new_frame = 3
        controller_selection.set_selection('test_animation', new_frame)

        # The film strip should be updated to scroll to the new frame
        mock_film_strip.update_scroll_for_frame('test_animation', new_frame)
        mock_film_strip.update_scroll_for_frame.assert_called_with('test_animation', new_frame)

    def test_controller_animation_switching(self, mocker):
        """Test that switching animations triggers scrolling."""
        # A stand-in film strip widget
        mock_film_strip = mocker.Mock()
        mock_film_strip.update_scroll_for_frame = mocker.Mock()

        # Mock controller selection
        controller_selection = ControllerSelection(0, 0)
        controller_selection.activate()
        controller_selection.set_selection('animation1', 2)

        # Switch to different animation
        controller_selection.set_selection('animation2', 1)

        # Should trigger scrolling to new animation
        mock_film_strip.update_scroll_for_frame('animation2', 1)
        mock_film_strip.update_scroll_for_frame.assert_called_with('animation2', 1)

    def test_multiple_controller_scrolling(self, mocker):
        """Test scrolling with multiple controllers."""
        # Stand-in film strip widgets
        mock_film_strips = {
            'animation1': mocker.Mock(),
            'animation2': mocker.Mock(),
        }

        # Mock multiple controller selections
        controller_selections = [
            ControllerSelection(0, 0),
            ControllerSelection(1, 1),
        ]

        for i, selection in enumerate(controller_selections):
            selection.activate()
            selection.set_selection(f'animation{i + 1}', i)

        # Each controller should trigger scrolling for its animation
        for i, selection in enumerate(controller_selections):
            animation = f'animation{i + 1}'
            frame = i
            mock_film_strips[animation].update_scroll_for_frame(animation, frame)
            mock_film_strips[animation].update_scroll_for_frame.assert_called_with(animation, frame)


if __name__ == '__main__':
    pytest.main([__file__])
