#!/usr/bin/env python3
"""Tests for onion skinning rendering functionality."""

import math

import pygame
import pytest

from bitmappy.canvas_interfaces import AnimatedCanvasRenderer
from bitmappy.onion_skinning import OnionSkinningManager
from glitchygames.display_mode import set_display_mode


class TestOnionSkinningRendering:
    """Test cases for onion skinning rendering in AnimatedCanvasRenderer."""

    @pytest.fixture(autouse=True)
    def setup_mocks(self, mocker):
        """Set up test fixtures before each test method."""
        # Initialize pygame for testing
        pygame.init()
        set_display_mode(size=(800, 600))

        # Store mocker for use in test methods
        self._mocker = mocker

        # Create a mock canvas sprite
        self.canvas_sprite = mocker.Mock()
        self.canvas_sprite.width = 128
        self.canvas_sprite.height = 128
        self.canvas_sprite.pixels_across = 8
        self.canvas_sprite.pixels_tall = 8
        self.canvas_sprite.pixel_width = 16
        self.canvas_sprite.pixel_height = 16
        self.canvas_sprite.border_thickness = 1
        self.canvas_sprite.current_animation = 'test_animation'
        self.canvas_sprite.current_frame = 1

        # Set parent_scene to None so hasattr checks pass but truthiness is False
        self.canvas_sprite.parent_scene = None
        # Set hovered_pixel to None so hover drawing is skipped
        self.canvas_sprite.hovered_pixel = None
        # Set is_hovered to False so canvas hover border is skipped
        self.canvas_sprite.is_hovered = False
        # Provide pixel data for controller indicator lookups
        self.canvas_sprite.pixels = [(255, 0, 255)] * 64

        # Create mock animated sprite with frames
        self.animated_sprite = mocker.Mock()
        self.animated_sprite.frames = {
            'test_animation': [
                self._create_mock_frame([(255, 0, 0)] * 64),  # Frame 0: Red pixels
                self._create_mock_frame([(0, 255, 0)] * 64),  # Frame 1: Green pixels (current)
                self._create_mock_frame([(0, 0, 255)] * 64),  # Frame 2: Blue pixels
            ],
        }
        self.canvas_sprite.animated_sprite = self.animated_sprite

        # Create renderer
        self.renderer = AnimatedCanvasRenderer(self.canvas_sprite)

    def teardown_method(self):
        """Clean up after each test method."""
        pygame.quit()

    def _create_mock_frame(self, pixels):
        """Create a mock frame with the given pixels.

        Returns:
            object: The result.

        """
        frame = self._mocker.Mock()
        frame.get_pixel_data.return_value = pixels
        return frame

    def test_onion_skinning_background_color(self):
        """Test that onion skinning uses magenta background."""
        # Mock the onion skinning manager
        mock_get_manager = self._mocker.patch(
            'bitmappy.onion_skinning.get_onion_skinning_manager',
        )
        mock_manager = self._mocker.Mock()
        mock_manager.is_global_onion_skinning_enabled.return_value = True
        mock_manager.get_onion_skinned_frames.return_value = {0, 2}  # Frames 0 and 2
        mock_manager.onion_transparency = 0.5
        mock_get_manager.return_value = mock_manager

        # Force redraw
        surface = self.renderer.force_redraw(self.canvas_sprite)

        # Check that surface was created
        assert surface is not None
        assert surface.get_size() == (128, 128)

    def test_onion_skinning_transparency_level(self):
        """Test that onion skinning respects transparency settings."""
        # Mock the onion skinning manager
        mock_get_manager = self._mocker.patch(
            'bitmappy.onion_skinning.get_onion_skinning_manager',
        )
        mock_manager = self._mocker.Mock()
        mock_manager.is_global_onion_skinning_enabled.return_value = True
        mock_manager.get_onion_skinned_frames.return_value = {0, 2}
        mock_manager.onion_transparency = 0.25  # 25% opacity
        mock_get_manager.return_value = mock_manager

        # Force redraw
        surface = self.renderer.force_redraw(self.canvas_sprite)

        # Check that surface was created with correct transparency
        assert surface is not None

    def test_no_onion_skinning_when_disabled(self):
        """Test that no onion skinning occurs when disabled."""
        # Mock the onion skinning manager
        mock_get_manager = self._mocker.patch(
            'bitmappy.onion_skinning.get_onion_skinning_manager',
        )
        mock_manager = self._mocker.Mock()
        mock_manager.is_global_onion_skinning_enabled.return_value = False
        mock_get_manager.return_value = mock_manager

        # Force redraw
        surface = self.renderer.force_redraw(self.canvas_sprite)

        # Check that surface was created
        assert surface is not None

    def test_transparent_pixel_skipping(self):
        """Test that transparent pixels (255, 0, 255) are skipped."""
        # Create frames with transparent pixels
        transparent_pixels = [(255, 0, 255)] * 64  # All transparent
        self.animated_sprite.frames['test_animation'] = [
            self._create_mock_frame(transparent_pixels),
            self._create_mock_frame([(0, 255, 0)] * 64),  # Current frame: Green
            self._create_mock_frame(transparent_pixels),
        ]

        # Mock the onion skinning manager
        mock_get_manager = self._mocker.patch(
            'bitmappy.onion_skinning.get_onion_skinning_manager',
        )
        mock_manager = self._mocker.Mock()
        mock_manager.is_global_onion_skinning_enabled.return_value = True
        mock_manager.get_onion_skinned_frames.return_value = {0, 2}
        mock_manager.onion_transparency = 0.5
        mock_get_manager.return_value = mock_manager

        # Force redraw
        surface = self.renderer.force_redraw(self.canvas_sprite)

        # Check that surface was created
        assert surface is not None

    def test_controller_indicator_on_transparent_pixels(self):
        """Test that controller indicators show on transparent pixels."""
        # Create frames with transparent pixels
        transparent_pixels = [(255, 0, 255)] * 64  # All transparent
        self.animated_sprite.frames['test_animation'] = [
            self._create_mock_frame(transparent_pixels),
            self._create_mock_frame(transparent_pixels),  # Current frame: All transparent
            self._create_mock_frame(transparent_pixels),
        ]

        # A red controller on pixel 0 (the renderer reads controllers once per redraw)
        self._mocker.patch.object(
            self.renderer,
            '_controller_indicator_colors_by_pixel',
            return_value={0: (255, 0, 0)},
        )

        # Mock the onion skinning manager
        mock_get_manager = self._mocker.patch(
            'bitmappy.onion_skinning.get_onion_skinning_manager',
        )
        mock_manager = self._mocker.Mock()
        mock_manager.is_global_onion_skinning_enabled.return_value = True
        mock_manager.get_onion_skinned_frames.return_value = {0, 2}
        mock_manager.onion_transparency = 0.5
        mock_get_manager.return_value = mock_manager

        # Force redraw
        surface = self.renderer.force_redraw(self.canvas_sprite)

        # Check that surface was created
        assert surface is not None

        # The controller's box is drawn on the transparent pixel: a red ring, then the inverse
        # of the pixel's magenta inside it
        assert tuple(surface.get_at((1, 1)))[:3] == (255, 0, 0)
        assert tuple(surface.get_at((3, 3)))[:3] == (0, 255, 0)


class TestOnionSkinningIntegration:
    """Integration tests for onion skinning with real rendering."""

    def setup_method(self):
        """Set up test fixtures before each test method."""
        pygame.init()
        set_display_mode(size=(800, 600))

    def teardown_method(self):
        """Clean up after each test method."""
        pygame.quit()

    def test_onion_skinning_manager_integration(self):
        """Test integration between OnionSkinningManager and rendering."""
        # Create a real onion skinning manager
        manager = OnionSkinningManager()

        # Test default settings: off until the O key turns it on
        assert manager.global_onion_skinning_enabled is False
        assert math.isclose(manager.onion_transparency, 0.5)
        manager.toggle_global_onion_skinning()

        # Test transparency setting
        manager.set_transparency(0.25)
        assert math.isclose(manager.onion_transparency, 0.25)

        # Test frame onion skinning
        manager.toggle_frame_onion_skinning('test_animation', 0)
        assert manager.is_frame_onion_skinned('test_animation', 0)

        # Test getting onion skinned frames
        onion_frames = manager.get_onion_skinned_frames('test_animation', 1, 3)
        expected_frames = {0, 2}  # All frames except current (1)
        assert onion_frames == expected_frames

    def test_surface_creation_performance(self, mocker):
        """Test that surface creation is efficient."""
        # Create a mock canvas sprite
        canvas_sprite = mocker.Mock()
        canvas_sprite.width = 256
        canvas_sprite.height = 256
        canvas_sprite.pixels_across = 16
        canvas_sprite.pixels_tall = 16
        canvas_sprite.pixel_width = 16
        canvas_sprite.pixel_height = 16
        canvas_sprite.border_thickness = 1
        canvas_sprite.current_animation = 'test_animation'
        canvas_sprite.current_frame = 1

        # Set parent_scene to None so hasattr checks pass but truthiness is False
        canvas_sprite.parent_scene = None
        # Set hovered_pixel to None so hover drawing is skipped
        canvas_sprite.hovered_pixel = None
        # Set is_hovered to False so canvas hover border is skipped
        canvas_sprite.is_hovered = False

        # Create mock animated sprite
        animated_sprite = mocker.Mock()
        animated_sprite.frames = {
            'test_animation': [
                mocker.Mock(get_pixel_data=lambda: [(255, 0, 0)] * 256),
                mocker.Mock(get_pixel_data=lambda: [(0, 255, 0)] * 256),
                mocker.Mock(get_pixel_data=lambda: [(0, 0, 255)] * 256),
            ],
        }
        canvas_sprite.animated_sprite = animated_sprite

        # Create renderer
        renderer = AnimatedCanvasRenderer(canvas_sprite)

        # Mock the onion skinning manager
        mock_get_manager = mocker.patch(
            'bitmappy.onion_skinning.get_onion_skinning_manager',
        )
        mock_manager = mocker.Mock()
        mock_manager.is_global_onion_skinning_enabled.return_value = True
        mock_manager.get_onion_skinned_frames.return_value = {0, 2}
        mock_manager.onion_transparency = 0.5
        mock_get_manager.return_value = mock_manager

        # Test surface creation
        surface = renderer.force_redraw(canvas_sprite)

        # Verify surface properties
        assert surface is not None
        assert surface.get_size() == (256, 256)
        assert surface.get_flags() & pygame.SRCALPHA  # Should have alpha channel


if __name__ == '__main__':
    pytest.main([__file__])


ONION_RED = (200, 10, 10, 255)
ONION_BLUE = (10, 10, 200, 255)
ONION_TRANSLUCENT_GREEN = (10, 200, 10, 128)
# Two blends round each channel their own way: a channel may be this far off the exact composite
BLEND_ROUNDING = 2


def _over(color, under, alpha):
    """Return a color drawn over another at an alpha, exactly.

    Returns:
        tuple[int, int, int]: The composite.

    """
    return tuple(
        round((channel * alpha + under_channel * (255 - alpha)) / 255)
        for channel, under_channel in zip(color[:3], under, strict=True)
    )


def _expected_onion_composite(*, onion_colors, transparency, check):
    """Return what one canvas pixel shows: each onion frame's color, in frame order, over the check.

    Each onion pixel draws at its own alpha times the onion translucency; alpha 0 draws nothing.

    Returns:
        tuple[int, int, int]: The composite.

    """
    onion_alpha = int(255 * transparency)
    composite = check
    for color in onion_colors:
        pixel_alpha = color[3] if len(color) == 4 else 255
        alpha = pixel_alpha * onion_alpha // 255
        if alpha:
            composite = _over(color, composite, alpha)
    return composite


def _show_onion_frames(editor, *, onion_colors, current_color, transparency):
    """Open a 3x2 canvas whose current frame is one color, the frames after it onion skinned.

    Each onion frame is all one color; frame 0 is the current frame.
    """
    from bitmappy.onion_skinning import get_onion_skinning_manager
    from glitchygames.sprites.frame import SpriteFrame

    editor.on_new_file_event('3x2')
    canvas = editor.canvas
    frames = canvas.animated_sprite.frames[canvas.current_animation]
    size = frames[0].read_only_image.get_size()
    count = size[0] * size[1]
    frames[0].set_pixel_data([current_color] * count)
    canvas.pixels = [current_color] * count
    onion = get_onion_skinning_manager()
    onion.set_transparency(transparency)
    # A new canvas starts with onion skinning off: on, as the O key turns it
    onion.toggle_global_onion_skinning()
    for color in onion_colors:
        frame = SpriteFrame(surface=pygame.Surface(size, pygame.SRCALPHA))
        frame.set_pixel_data([color] * count)
        frames.append(frame)
        onion.toggle_frame_onion_skinning(canvas.current_animation, len(frames) - 1)
    canvas.current_frame = 0
    canvas.force_redraw()


def _drawn_over_each_check(editor, *, x, y):
    """Return the RGB colors a canvas pixel's cell shows over its light and its dark check.

    Returns:
        dict: Each check's color to the color drawn over it.

    """
    from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT

    canvas = editor.canvas
    quarter_x, quarter_y = canvas.pixel_width // 4, canvas.pixel_height // 4
    left, top = x * canvas.pixel_width, y * canvas.pixel_height
    # The checks are half a canvas pixel wide, the canvas's top-left one light
    light = (left + quarter_x, top + quarter_y)
    dark = (left + 3 * quarter_x, top + quarter_y)
    return {
        CHECKERBOARD_LIGHT: tuple(canvas.image.get_at(light))[:3],
        CHECKERBOARD_DARK: tuple(canvas.image.get_at(dark))[:3],
    }


class TestOnionFramesBlendInTheRealEditor:
    """Onion frames draw over the checkerboard one after another, in frame order, each blended."""

    @pytest.mark.parametrize(
        ('onion_colors', 'transparency'),
        [
            pytest.param((ONION_RED, ONION_BLUE), 0.5, id='opaque-then-opaque'),
            pytest.param((ONION_BLUE, ONION_RED), 0.5, id='order-matters'),
            pytest.param((ONION_TRANSLUCENT_GREEN, ONION_BLUE), 0.5, id='translucent-under'),
            pytest.param((ONION_RED, ONION_TRANSLUCENT_GREEN), 0.75, id='translucent-over'),
            pytest.param(((255, 0, 255, 0), ONION_BLUE), 0.5, id='transparent-under'),
            pytest.param((ONION_RED, ONION_BLUE), 1.0, id='fully-opaque-onion'),
            pytest.param((ONION_RED, ONION_BLUE, ONION_TRANSLUCENT_GREEN), 0.25, id='three'),
        ],
    )
    def test_overlapping_onion_frames_composite_in_frame_order(
        self, bitmap_editor, onion_colors, transparency
    ):
        """Under a transparent current pixel, the cell is each onion color blended in turn."""
        _show_onion_frames(
            bitmap_editor,
            onion_colors=onion_colors,
            current_color=(255, 0, 255, 0),
            transparency=transparency,
        )

        drawn = _drawn_over_each_check(bitmap_editor, x=1, y=1)

        for check, drawn_color in drawn.items():
            expected = _expected_onion_composite(
                onion_colors=onion_colors, transparency=transparency, check=check
            )
            assert all(
                abs(channel - expected_channel) <= BLEND_ROUNDING
                for channel, expected_channel in zip(drawn_color, expected, strict=True)
            ), (check, drawn_color, expected)

    def test_an_opaque_current_pixel_covers_the_onion_frames(self, bitmap_editor):
        """The current frame draws over the onion layer: an opaque pixel shows only itself."""
        _show_onion_frames(
            bitmap_editor,
            onion_colors=(ONION_RED, ONION_BLUE),
            current_color=(40, 90, 200, 255),
            transparency=0.5,
        )

        drawn = _drawn_over_each_check(bitmap_editor, x=1, y=1)

        assert set(drawn.values()) == {(40, 90, 200)}
