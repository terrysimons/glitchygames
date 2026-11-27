#!/usr/bin/env python3
"""Test frame copy/paste functionality in BitmapEditorScene.

This module tests the copy and paste functionality for frames in the film selector,
including keyboard shortcuts, undo/redo integration, and clipboard management.
"""

import math

import pygame
import pytest

from bitmappy.editor import BitmapEditorScene
from bitmappy.history.undo_redo import OperationType
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame


def _real_frame(*, color, duration):
    """Build a real 8x8 SpriteFrame painted in one colour.

    Returns:
        SpriteFrame: The frame.

    """
    frame = SpriteFrame(pygame.Surface((8, 8), pygame.SRCALPHA), duration=duration)
    frame.set_pixel_data([color] * 64)
    return frame


class TestFrameCopyPaste:
    """Test frame copy/paste functionality."""

    @pytest.fixture(autouse=True)
    def setup_mocks(self, mocker):
        """Keep the mocker fixture for the tests."""
        self._mocker = mocker

    def setup_method(self):
        """Set up test fixtures using centralized mocks."""
        # Create mock options
        self.mock_options = {
            'balls': 1,
            'fps': 60,
            'resolution': '800x600',
            'windowed': True,
            'use_gfxdraw': False,
            'update_type': 'update',
            'fps_refresh_rate': 1000,
            'profile': False,
            'test_flag': False,
            'font_name': 'Arial',
            'font_size': 16,
            'font_bold': False,
            'font_italic': False,
            'font_antialias': True,
            'font_dpi': 72,
            'font_system': 'pygame',
            'log_level': 'info',
            'no_unhandled_events': False,
        }

    def create_mock_scene(self):
        """Create a mock scene using centralized mocks.

        Returns:
            object: The newly created mock scene.

        """
        # A stand-in scene: only the copy/paste and key-routing methods are real
        scene = self._mocker.Mock()

        # Add the key down handler for testing keyboard shortcuts
        scene.on_key_down_event = BitmapEditorScene.on_key_down_event.__get__(
            scene,
            BitmapEditorScene,
        )

        # Initialize frame operations manager (extracted subsystem)
        from bitmappy.frame_operations import FrameOperationManager

        scene._frame_operations = FrameOperationManager(scene)

        return scene

    def test_copy_frame_basic_functionality(self):
        """Test basic frame copying functionality."""
        # Create scene with mock canvas and animated sprite
        scene = self.create_mock_scene()

        # A real animated sprite with one real 8x8 red frame
        animated_sprite = AnimatedSprite()
        animated_sprite.add_animation('test_anim', [_real_frame(color=(255, 0, 0), duration=0.5)])

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = animated_sprite
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # Test copy operation
        scene._frame_operations.handle_copy_frame()

        # Verify clipboard was set
        assert scene._frame_operations._frame_clipboard is not None
        assert [
            tuple(pixel)[:3] for pixel in scene._frame_operations._frame_clipboard['pixels']
        ] == [(255, 0, 0)] * 64
        assert scene._frame_operations._frame_clipboard['width'] == 8
        assert scene._frame_operations._frame_clipboard['height'] == 8
        assert math.isclose(scene._frame_operations._frame_clipboard['duration'], 0.5)
        assert scene._frame_operations._frame_clipboard['animation'] == 'test_anim'
        assert scene._frame_operations._frame_clipboard['frame'] == 0

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'No canvas available for frame copying'
    )
    def test_copy_frame_no_canvas(self):
        """Test copy frame when no canvas is available."""
        scene = self.create_mock_scene()
        scene.canvas = None

        # Should not raise exception, just log warning
        scene._frame_operations.handle_copy_frame()

        # Clipboard should remain None
        assert scene._frame_operations._frame_clipboard is None

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'not found for copying'
    )
    def test_copy_frame_no_selection(self):
        """Test copy frame when no frame is selected."""
        scene = self.create_mock_scene()
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = self._mocker.Mock()
        scene.canvas.animated_sprite._animations = {}
        # No selected_animation or selected_frame set

        # Should not raise exception, just log warning
        scene._frame_operations.handle_copy_frame()

        # Clipboard should remain None
        assert scene._frame_operations._frame_clipboard is None

    def test_paste_frame_basic_functionality(self):
        """Test basic frame pasting functionality."""
        # Create scene with mock canvas and animated sprite
        scene = self.create_mock_scene()

        # A real animated sprite whose one real 8x8 frame is green
        target_frame = _real_frame(color=(0, 255, 0), duration=0.5)
        animated_sprite = AnimatedSprite()
        animated_sprite.add_animation('test_anim', [target_frame])

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = animated_sprite
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # Set up clipboard with frame data
        scene._frame_operations._frame_clipboard = {
            'pixels': [(255, 0, 0)] * 64,
            'width': 8,
            'height': 8,
            'duration': 1.0,
            'animation': 'source_anim',
            'frame': 1,
        }

        # Mock undo/redo manager
        scene.undo_redo_manager = self._mocker.Mock()
        scene.undo_redo_manager.push_frame_command = self._mocker.Mock()

        # Test paste operation
        scene._frame_operations.handle_paste_frame()

        # Verify frame data was applied: the frame's pixels and its drawn image are red
        assert [tuple(pixel)[:3] for pixel in target_frame.get_pixel_data()] == [(255, 0, 0)] * 64
        assert tuple(target_frame.image.get_at((0, 0)))[:3] == (255, 0, 0)
        assert tuple(target_frame.image.get_at((7, 7)))[:3] == (255, 0, 0)
        assert math.isclose(target_frame.duration, 1.0)

        # Verify undo/redo command was pushed
        scene.undo_redo_manager.push_frame_command.assert_called_once()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.frame_operations',
        'Cannot paste frame: dimension mismatch (clipboard: 8x8, target: 16x16)',
    )
    def test_paste_frame_dimension_mismatch(self):
        """Test paste frame with dimension mismatch."""
        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = self._mocker.Mock()
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # Mock target frame with different dimensions
        target_frame = self._mocker.Mock(spec=SpriteFrame)
        target_frame.get_size.return_value = (16, 16)  # Different from clipboard

        scene.canvas.animated_sprite._animations = {'test_anim': [target_frame]}

        # Set up clipboard with different dimensions
        scene._frame_operations._frame_clipboard = {
            'pixels': [(255, 0, 0)] * 64,  # 8x8
            'width': 8,
            'height': 8,
            'duration': 1.0,
            'animation': 'source_anim',
            'frame': 1,
        }

        # Test paste operation - should fail due to dimension mismatch
        scene._frame_operations.handle_paste_frame()

        # Frame should not be modified
        target_frame.set_pixel_data.assert_not_called()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.frame_operations', 'No frame data in clipboard to paste'
    )
    def test_paste_frame_no_clipboard(self):
        """Test paste frame when no clipboard data is available."""
        scene = self.create_mock_scene()
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = self._mocker.Mock()
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0
        scene._frame_operations._frame_clipboard = None

        # Should not raise exception, just log warning
        scene._frame_operations.handle_paste_frame()

    def test_keyboard_shortcuts_copy(self):
        """Test Ctrl+C keyboard shortcut for copying."""
        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = self._mocker.Mock()
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # Mock frame
        mock_frame = self._mocker.Mock(spec=SpriteFrame)
        mock_frame.get_pixel_data.return_value = [(255, 0, 0)] * 64
        mock_frame.get_size.return_value = (8, 8)
        mock_frame.duration = 0.5

        scene.canvas.animated_sprite._animations = {'test_anim': [mock_frame]}

        # Ensure no early returns by mocking attributes that might cause them
        scene.debug_text = self._mocker.Mock()
        scene.debug_text.is_active = False

        # Bind the intermediate methods from BitmapEditorScene so that
        # on_key_down_event can route through to _handle_ctrl_key_shortcuts.
        # Without these, the mock object's auto-generated methods return truthy
        # Mock objects instead of False, causing early returns.
        scene._slider_manager = self._mocker.Mock()
        scene._slider_manager.handle_slider_text_input = self._mocker.Mock(return_value=False)
        scene._slider_manager.is_any_controller_in_slider_mode = self._mocker.Mock(
            return_value=False,
        )
        scene._handle_film_strip_text_input = (
            BitmapEditorScene._handle_film_strip_text_input.__get__(scene, BitmapEditorScene)
        )
        scene._handle_key_down_actions = BitmapEditorScene._handle_key_down_actions.__get__(
            scene,
            BitmapEditorScene,
        )
        scene._handle_ctrl_key_shortcuts = BitmapEditorScene._handle_ctrl_key_shortcuts.__get__(
            scene,
            BitmapEditorScene,
        )

        # Mock the copy method on the frame operations manager
        scene._frame_operations.handle_copy_frame = self._mocker.Mock()

        # Create Ctrl+C event
        event = self._mocker.Mock()
        event.key = pygame.K_c
        event.mod = pygame.KMOD_CTRL

        # Mock film_strips to prevent early return from film strip editing check
        scene.film_strips = {}

        # Test keyboard event handling
        scene.on_key_down_event(event)

        # Verify copy was called
        scene._frame_operations.handle_copy_frame.assert_called_once()

    def test_keyboard_shortcuts_paste(self):
        """Test Ctrl+V keyboard shortcut for pasting."""
        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = self._mocker.Mock()
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # Ensure no early returns by mocking attributes that might cause them
        scene.debug_text = self._mocker.Mock()
        scene.debug_text.is_active = False

        # Bind the intermediate methods from BitmapEditorScene so that
        # on_key_down_event can route through to _handle_ctrl_key_shortcuts.
        # Without these, the mock object's auto-generated methods return truthy
        # Mock objects instead of False, causing early returns.
        scene._slider_manager = self._mocker.Mock()
        scene._slider_manager.handle_slider_text_input = self._mocker.Mock(return_value=False)
        scene._slider_manager.is_any_controller_in_slider_mode = self._mocker.Mock(
            return_value=False,
        )
        scene._handle_film_strip_text_input = (
            BitmapEditorScene._handle_film_strip_text_input.__get__(scene, BitmapEditorScene)
        )
        scene._handle_key_down_actions = BitmapEditorScene._handle_key_down_actions.__get__(
            scene,
            BitmapEditorScene,
        )
        scene._handle_ctrl_key_shortcuts = BitmapEditorScene._handle_ctrl_key_shortcuts.__get__(
            scene,
            BitmapEditorScene,
        )

        # Mock the paste method on the frame operations manager
        scene._frame_operations.handle_paste_frame = self._mocker.Mock()

        # Create Ctrl+V event
        event = self._mocker.Mock()
        event.key = pygame.K_v
        event.mod = pygame.KMOD_CTRL

        # Mock film_strips to prevent early return from film strip editing check
        scene.film_strips = {}

        # Test keyboard event handling
        scene.on_key_down_event(event)

        # Verify paste was called
        scene._frame_operations.handle_paste_frame.assert_called_once()

    def test_undo_redo_integration(self):
        """Test that copy/paste operations are properly integrated with undo/redo."""
        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = AnimatedSprite()
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # Mock target frame
        target_frame = self._mocker.Mock(spec=SpriteFrame)
        target_frame.get_pixel_data.return_value = [(0, 255, 0)] * 64
        target_frame.get_size.return_value = (8, 8)
        target_frame.duration = 0.5
        target_frame.set_pixel_data = self._mocker.Mock()

        scene.canvas.animated_sprite.animation_data = {'test_anim': [target_frame]}

        # Set up clipboard
        scene._frame_operations._frame_clipboard = {
            'pixels': [(255, 0, 0)] * 64,
            'width': 8,
            'height': 8,
            'duration': 1.0,
            'animation': 'source_anim',
            'frame': 1,
        }

        # Mock undo/redo manager
        scene.undo_redo_manager.push_frame_command = self._mocker.Mock()

        # Test paste operation
        scene._frame_operations.handle_paste_frame()

        # Verify command was pushed with correct type
        scene.undo_redo_manager.push_frame_command.assert_called_once()
        pushed_command = scene.undo_redo_manager.push_frame_command.call_args[0][2]
        assert pushed_command.operation_type == OperationType.FRAME_PASTE

    def test_frame_paste_command_execute(self):
        """Test that FramePasteCommand.execute() applies frame data correctly."""
        from bitmappy.history.commands import FramePasteCommand

        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = AnimatedSprite()
        scene.selected_animation = 'test_anim'
        scene.selected_frame = 0

        # A real green target frame
        target_frame = _real_frame(color=(0, 255, 0), duration=0.5)

        scene.canvas.animated_sprite.animation_data = {'test_anim': [target_frame]}

        # Create and execute a FramePasteCommand
        command = FramePasteCommand(
            editor=scene,
            animation='test_anim',
            frame=0,
            old_pixels=[(0, 255, 0)] * 64,
            old_duration=0.5,
            new_pixels=[(255, 0, 0)] * 64,
            new_duration=1.0,
        )
        result = command.execute()

        # Verify success
        assert result is True
        assert [tuple(pixel)[:3] for pixel in target_frame.get_pixel_data()] == [(255, 0, 0)] * 64
        assert tuple(target_frame.image.get_at((3, 3)))[:3] == (255, 0, 0)
        assert math.isclose(target_frame.duration, 1.0)

    @pytest.mark.expected_log(
        'WARNING',
        'bitmappy.history.commands',
        "Animation 'nonexistent_anim' not found for frame paste",
    )
    def test_frame_paste_command_invalid_animation(self):
        """Test FramePasteCommand with invalid animation."""
        from bitmappy.history.commands import FramePasteCommand

        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = AnimatedSprite()
        scene.canvas.animated_sprite.animation_data = {}

        # Test executing a paste command to non-existent animation
        command = FramePasteCommand(
            editor=scene,
            animation='nonexistent_anim',
            frame=0,
            old_pixels=[(0, 255, 0)] * 64,
            old_duration=0.5,
            new_pixels=[(255, 0, 0)] * 64,
            new_duration=1.0,
        )
        result = command.execute()

        # Verify failure
        assert result is False

    @pytest.mark.expected_log(
        'WARNING', 'bitmappy.history.commands', "Frame 0 not found in animation 'test_anim"
    )
    def test_frame_paste_command_invalid_frame(self):
        """Test FramePasteCommand with invalid frame index."""
        from bitmappy.history.commands import FramePasteCommand

        scene = self.create_mock_scene()

        # Set up scene state
        scene.canvas = self._mocker.Mock()
        scene.canvas.animated_sprite = AnimatedSprite()
        scene.canvas.animated_sprite.animation_data = {
            'test_anim': [],  # Empty frames list
        }

        # Test executing a paste command to non-existent frame
        command = FramePasteCommand(
            editor=scene,
            animation='test_anim',
            frame=0,
            old_pixels=[(0, 255, 0)] * 64,
            old_duration=0.5,
            new_pixels=[(255, 0, 0)] * 64,
            new_duration=1.0,
        )
        result = command.execute()

        # Verify failure
        assert result is False

    def test_clipboard_persistence(self):
        """Test that clipboard data persists between operations."""
        scene = self.create_mock_scene()

        # Set up initial clipboard
        scene._frame_operations._frame_clipboard = {
            'pixels': [(255, 0, 0)] * 64,
            'width': 8,
            'height': 8,
            'duration': 1.0,
            'animation': 'source_anim',
            'frame': 1,
        }

        # Verify clipboard persists
        assert scene._frame_operations._frame_clipboard is not None
        assert scene._frame_operations._frame_clipboard['pixels'] == [(255, 0, 0)] * 64

        # Test that clipboard can be overwritten
        scene._frame_operations._frame_clipboard = {
            'pixels': [(0, 255, 0)] * 64,
            'width': 8,
            'height': 8,
            'duration': 0.5,
            'animation': 'new_anim',
            'frame': 2,
        }

        assert scene._frame_operations._frame_clipboard['pixels'] == [(0, 255, 0)] * 64
        assert math.isclose(scene._frame_operations._frame_clipboard['duration'], 0.5)
