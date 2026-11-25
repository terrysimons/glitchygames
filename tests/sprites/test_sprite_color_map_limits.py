"""Test suite for glyph limit enforcement across all sprite modes.

A sprite file holds as many colors as the glyph list has glyphs (SPRITE_GLYPHS, about 39,000);
the legacy INI format keeps to the core 64. This module tests that each limit is enforced across
static sprites, animated sprites, and legacy sprites, and that 65 colors no longer fail.
"""

import tempfile
import time
from pathlib import Path

import pygame
import pytest
from scripts.raw_sprite_loader import BitmappyLegacySprite

from glitchygames.sprites import CORE_SPRITE_GLYPHS, SPRITE_GLYPHS, BitmappySprite
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from tests.logged_messages import logged_messages

# Constants for test values
CHARACTER_LIMIT = 64
EXPECTED_ERROR_COUNT_2 = 2

# How many colors the writers hold: one glyph each
GLYPH_LIST_LIMIT = len(SPRITE_GLYPHS)


def distinct_colors(count):
    """Return ``count`` distinct opaque colors, none of them the magenta transparency key.

    Returns:
        The colors.

    """
    return [(index % 256, (index // 256) % 256, index // 65536) for index in range(count)]


class TestCharacterLimitEnforcement:
    """Test character limit enforcement across all sprite modes."""

    def setup_method(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.temp_path = Path(self.temp_dir)

    @staticmethod
    def test_character_limit_constant():
        """Test that the character limit is properly defined."""
        glyphs = CORE_SPRITE_GLYPHS
        assert len(glyphs) == CHARACTER_LIMIT, 'CORE_SPRITE_GLYPHS should be exactly 64 characters'
        assert SPRITE_GLYPHS.startswith(glyphs)
        assert len(SPRITE_GLYPHS) > CHARACTER_LIMIT

        # Check that it contains expected character types
        assert any(c.isupper() for c in glyphs), 'Should contain uppercase letters'
        assert any(c.islower() for c in glyphs), 'Should contain lowercase letters'
        assert any(c.isdigit() for c in glyphs), 'Should contain digits'

        # Check for dangerous characters
        dangerous_chars = {'\n', '\r', '\t', '\0', '\b', '\f', '\v', '\a'}
        for char in dangerous_chars:
            assert char not in SPRITE_GLYPHS, f"Dangerous character '{char}' found in glyphs"

        # Test that we can create exactly 64 unique colors
        colors = []
        for i in range(CHARACTER_LIMIT):
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            colors.append((r, g, b))

        # All colors should be unique
        assert len(set(colors)) == CHARACTER_LIMIT, 'Should be able to create 64 unique colors'

    def test_static_sprite_character_limit(self, mocker):
        """Test character limit enforcement in static sprites."""
        # Create sprite with exactly 64 colors (should work)
        sprite = BitmappySprite(x=0, y=0, width=8, height=8, name='test_64_colors')

        colors = []
        for i in range(64):
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            colors.append((r, g, b))

        # Set up pixel data
        pixels = []
        for y in range(8):
            for x in range(8):
                color_index = (x + y) % len(colors)
                pixels.append(colors[color_index])

        sprite.pixels = pixels
        sprite.pixels_across = 8
        sprite.pixels_tall = 8

        # Should not raise error
        toml_file = self.temp_path / 'test_64_colors.toml'
        sprite.save(str(toml_file), 'toml')
        assert toml_file.exists()

        # Test with 65 colors (saves: the list holds far more than 64)
        sprite.pixels = [*colors, (255, 255, 255)]  # Add one more color
        sprite.pixels_across = 65
        sprite.pixels_tall = 1
        sprite.save(str(toml_file), 'toml')
        assert toml_file.read_text(encoding='utf-8').count('[colors.') == 65

        # Test with one more color than the glyph list holds (should fail)
        sprite.pixels = distinct_colors(GLYPH_LIST_LIMIT + 1)
        sprite.pixels_across = GLYPH_LIST_LIMIT + 1
        sprite.pixels_tall = 1

        # Patch the sprite's logger to check what it logs (and keep the output quiet)
        mock_log = mocker.patch.object(sprite, 'log')
        with pytest.raises(ValueError, match='Too many colors'):
            sprite.save(str(toml_file), 'toml')

        # Verify the EXCEPTION log messages were called (inside except blocks)
        exception_args_list = logged_messages(mock_log.exception.call_args_list)
        assert any('Error in deflate' in msg for msg in exception_args_list)
        assert any('Error in save' in msg for msg in exception_args_list)

    def test_animated_sprite_character_limit(self):
        """Test character limit enforcement in animated sprites."""
        # Create animated sprite with exactly 64 colors (should work)
        animated_sprite = AnimatedSprite()
        animated_sprite.name = 'test_64_colors_animated'

        # Create colors
        colors = []
        for i in range(64):
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            colors.append((r, g, b))

        # Create frame with all colors
        frame = SpriteFrame(pygame.Surface((8, 8)))
        pixels: list[tuple[int, ...]] = [colors[i] for i in range(64)]  # 8x8 = 64 pixels

        frame.set_pixel_data(pixels)
        animated_sprite.add_animation('test_anim', [frame])

        # Should not raise error
        toml_file = self.temp_path / 'test_64_colors_animated.toml'
        animated_sprite.save(str(toml_file), 'toml')
        assert toml_file.exists()

        # Test with 65 colors (saves: the list holds far more than 64)
        frame.image = pygame.Surface((65, 1))
        more_pixels: list[tuple[int, ...]] = [*colors, (255, 255, 255)]  # Add one more color
        frame.set_pixel_data(more_pixels)
        animated_sprite.save(str(toml_file), 'toml')
        assert toml_file.read_text(encoding='utf-8').count('[colors.') == 65

        # Test with one more color than the glyph list holds (should fail)
        frame.image = pygame.Surface((GLYPH_LIST_LIMIT + 1, 1))
        overflow_pixels: list[tuple[int, ...]] = list(distinct_colors(GLYPH_LIST_LIMIT + 1))
        frame.set_pixel_data(overflow_pixels)

        with pytest.raises(ValueError, match='Too many colors'):
            animated_sprite.save(str(toml_file), 'toml')

    def test_legacy_sprite_character_limit(self):
        """Test character limit enforcement in legacy sprites."""
        # Create surface with exactly 64 colors (should work)
        surface = pygame.Surface((8, 8))

        colors = []
        for i in range(64):
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            colors.append((r, g, b))

        # Fill surface with colors
        for y in range(8):
            for x in range(8):
                color_index = (x + y) % len(colors)
                surface.set_at((x, y), colors[color_index])

        # Create legacy sprite
        legacy_sprite = BitmappyLegacySprite.__new__(BitmappyLegacySprite)
        legacy_sprite.image = surface
        legacy_sprite.rect = surface.get_rect()
        legacy_sprite.name = 'test_64_colors_legacy'

        # Should not raise error
        config = legacy_sprite.deflate()
        assert config is not None

        # Test with 65 colors (should fail)
        # Create a new surface with 65 unique colors
        surface_65 = pygame.Surface((65, 1))
        for i in range(65):
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            surface_65.set_at((i, 0), (r, g, b))

        legacy_sprite.image = surface_65
        legacy_sprite.rect = surface_65.get_rect()

        with pytest.raises(ValueError, match='Too many colors'):
            legacy_sprite.deflate()

    def test_mixed_animation_character_limit(self):
        """Test glyph limit enforcement across multiple animations."""
        animated_sprite = AnimatedSprite()
        animated_sprite.name = 'test_mixed_animations'

        # Two animations with different colors: together they are 65, which saves
        first_colors: list[tuple[int, ...]] = list(distinct_colors(33))
        frame1 = SpriteFrame(pygame.Surface((33, 1)))
        frame1.set_pixel_data(first_colors)
        animated_sprite.add_animation('anim1', [frame1])

        second_colors: list[tuple[int, ...]] = list(distinct_colors(65)[33:])
        frame2 = SpriteFrame(pygame.Surface((32, 1)))
        frame2.set_pixel_data(second_colors)
        animated_sprite.add_animation('anim2', [frame2])

        toml_file = self.temp_path / 'test_mixed_animations.toml'
        animated_sprite.save(str(toml_file), 'toml')
        assert toml_file.read_text(encoding='utf-8').count('[colors.') == 65

        # Together past the glyph list, the colors no longer fit (should fail)
        beyond_list: list[tuple[int, ...]] = list(distinct_colors(GLYPH_LIST_LIMIT + 1))
        frame1.image = pygame.Surface((GLYPH_LIST_LIMIT - 31, 1))
        frame1.set_pixel_data(beyond_list[: GLYPH_LIST_LIMIT - 31])
        frame2.set_pixel_data(beyond_list[GLYPH_LIST_LIMIT - 31 :][:32])
        with pytest.raises(ValueError, match='Too many colors'):
            animated_sprite.save(str(toml_file), 'toml')

    @pytest.mark.parametrize(
        ('width', 'height'),
        [
            (1, 64),  # 1x64 grid
            (2, 32),  # 2x32 grid
            (4, 16),  # 4x16 grid
            (8, 8),  # 8x8 grid
            (16, 4),  # 16x4 grid
            (32, 2),  # 32x2 grid
            (64, 1),  # 64x1 grid
        ],
    )
    def test_character_limit_edge_cases(self, width, height):
        """Test character limit enforcement with edge cases."""
        sprite = BitmappySprite(x=0, y=0, width=width, height=height, name=f'test_{width}x{height}')

        # Create 64 unique colors
        colors = []
        for i in range(64):
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            colors.append((r, g, b))

        # Set up pixel data
        pixels = []
        for y_pos in range(height):
            for x_pos in range(width):
                color_index = (x_pos + y_pos) % len(colors)
                pixels.append(colors[color_index])

        sprite.pixels = pixels
        sprite.pixels_across = width
        sprite.pixels_tall = height

        # Should not raise error
        toml_file = self.temp_path / f'test_{width}x{height}.toml'
        sprite.save(str(toml_file), 'toml')
        assert toml_file.exists()

    def test_character_limit_error_messages(self, mocker):
        """Test that character limit error messages are informative."""
        # Test static sprite error message
        sprite = BitmappySprite(x=0, y=0, width=8, height=8, name='test_error')

        # One more color than the glyph list holds, one pixel each
        sprite.pixels = distinct_colors(GLYPH_LIST_LIMIT + 1)
        sprite.pixels_across = GLYPH_LIST_LIMIT + 1
        sprite.pixels_tall = 1

        # Patch the sprite's logger to check what it logs (and keep the output quiet)
        mock_log = mocker.patch.object(sprite, 'log')
        with pytest.raises(ValueError, match='Too many colors'):
            sprite.save(str(self.temp_path / 'test_error.toml'), 'toml')

        # Verify the EXCEPTION log messages were called (inside except blocks)
        assert mock_log.exception.call_count == EXPECTED_ERROR_COUNT_2
        # Check that the log messages contain the expected content
        first_call = mock_log.exception.call_args_list[0][0][0]
        second_call = mock_log.exception.call_args_list[1][0][0]
        assert 'Error in deflate' in first_call
        assert 'Error in save' in second_call

    def test_character_limit_with_reserved_characters(self):
        """Test character limit enforcement with universal characters."""
        # Test that universal characters are used correctly
        sprite = BitmappySprite(x=0, y=0, width=8, height=8, name='test_reserved')

        # Create 64 colors including black and red (which map to universal characters)
        colors = [(0, 0, 0), (255, 0, 0)]  # Black and red - map to '.' and 'a'

        for i in range(62):  # Add 62 more colors
            r = (i * 3) % 256
            g = (i * 5) % 256
            b = (i * 7) % 256
            colors.append((r, g, b))

        # Set up pixel data
        pixels = []
        for y in range(8):
            for x in range(8):
                color_index = (x + y) % len(colors)
                pixels.append(colors[color_index])

        sprite.pixels = pixels
        sprite.pixels_across = 8
        sprite.pixels_tall = 8

        # Should not raise error (64 total colors using universal character set)
        toml_file = self.temp_path / 'test_reserved.toml'
        sprite.save(str(toml_file), 'toml')
        assert toml_file.exists()

        # Check that universal characters are used
        content = toml_file.read_text(encoding='utf-8')
        assert '[colors."."]' in content  # Black should map to '.'
        assert '[colors."a"]' in content  # Red should map to 'a'

    def test_character_limit_performance(self, mocker):
        """Test that character limit enforcement is efficient."""
        # Create a sprite with one more color than the glyph list holds
        sprite = BitmappySprite(x=0, y=0, width=8, height=8, name='test_performance')

        sprite.pixels = distinct_colors(GLYPH_LIST_LIMIT + 1)
        sprite.pixels_across = GLYPH_LIST_LIMIT + 1
        sprite.pixels_tall = 1

        # Measure time to detect limit violation
        start_time = time.time()

        # Patch the sprite's logger to check what it logs (and keep the output quiet)
        mock_log = mocker.patch.object(sprite, 'log')
        with pytest.raises(ValueError, match='Too many colors'):
            sprite.save(str(self.temp_path / 'test_performance.toml'), 'toml')

        # Verify the EXCEPTION log messages were called (inside except blocks)
        assert mock_log.exception.call_count == EXPECTED_ERROR_COUNT_2
        # Check that the log messages contain the expected content
        first_call = mock_log.exception.call_args_list[0][0][0]
        second_call = mock_log.exception.call_args_list[1][0][0]
        assert 'Error in deflate' in first_call
        assert 'Error in save' in second_call

        end_time = time.time()
        execution_time = end_time - start_time

        # Should be fast (less than 1 second)
        assert execution_time < 1.0, 'Character limit enforcement should be fast'

    def test_character_mapping_consistency(self):
        """Test that character mapping is consistent across different save modes."""
        # Create a sprite with specific colors
        sprite = BitmappySprite(x=0, y=0, width=4, height=4, name='test_consistency')

        colors = [
            (255, 0, 0),  # Red
            (0, 255, 0),  # Green
            (0, 0, 255),  # Blue
            (255, 255, 255),  # White
        ]

        pixels = []
        for y in range(4):
            for x in range(4):
                color_index = (x + y) % len(colors)
                pixels.append(colors[color_index])

        sprite.pixels = pixels
        sprite.pixels_across = 4
        sprite.pixels_tall = 4

        # Save in TOML format
        toml_file = self.temp_path / 'test_consistency.toml'
        sprite.save(str(toml_file), 'toml')

        # File should exist
        assert toml_file.exists()

        # Check TOML content
        toml_content = toml_file.read_text(encoding='utf-8')
        assert '[sprite]' in toml_content
        assert 'name = "test_consistency"' in toml_content
        assert 'pixels =' in toml_content
        # Should have individual color sections
        assert '[colors."."]' in toml_content or '[colors."a"]' in toml_content

    def test_sequential_character_assignment(self):
        """Test that characters are assigned sequentially from SPRITE_GLYPHS."""
        sprite = BitmappySprite(x=0, y=0, width=4, height=4, name='test_sequential')

        # Use colors that should map to sequential characters
        colors = [
            (0, 0, 0),  # Black - should map to 'A'
            (255, 0, 0),  # Red - should map to 'B'
            (0, 255, 0),  # Green - should map to 'C'
            (0, 0, 255),  # Blue - should map to 'D'
        ]

        pixels = []
        for y in range(4):
            for x in range(4):
                color_index = (x + y) % len(colors)
                pixels.append(colors[color_index])

        sprite.pixels = pixels
        sprite.pixels_across = 4
        sprite.pixels_tall = 4

        # Save and check that sequential characters are used
        toml_file = self.temp_path / 'test_sequential.toml'
        sprite.save(str(toml_file), 'toml')

        content = toml_file.read_text(encoding='utf-8')

        # Should have TOML structure with individual color sections
        assert '[sprite]' in content
        assert 'name = "test_sequential"' in content
        assert 'pixels =' in content

        # Should have individual color sections using SPRITE_GLYPHS characters, each quoted as
        # the engine's one sprite writer writes them
        assert '[colors."."]' in content
        assert '[colors."a"]' in content
        assert '[colors."A"]' in content
        assert '[colors."b"]' in content
