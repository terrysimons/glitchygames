"""Test pixel saving functionality in bitmap editor."""

from bitmappy.toml_processing import (
    collect_unique_colors_from_pixels,
)


class TestPixelSaving:
    """Test pixel saving functionality."""

    def test_collect_unique_colors_from_pixels(self):
        """Test that unique colors are correctly extracted from pixel data."""
        test_pixels = [
            (255, 0, 0, 255),  # Red
            (0, 255, 0, 255),  # Green
            (0, 0, 255, 255),  # Blue
            (255, 255, 0, 255),  # Yellow
            (255, 0, 255, 255),  # Magenta
        ]

        unique_colors = collect_unique_colors_from_pixels(test_pixels)

        # Each color keeps its alpha; opaque magenta is a color like the others (format version 2)
        assert unique_colors == set(test_pixels)
        assert len(unique_colors) == 5, f'Expected 5 unique colors, got {len(unique_colors)}'
