"""PNG loading, drops, the AI's frame text and sprite descriptions, on the real editor.

Every test builds the real editor (conftest's ``bitmap_editor``) and works through what it does:
real PNG and sprite files, real drop events, the editor's own AI and file managers, and the
canvas, frames and text box they change. (Converted from stand-in scenes for ty's check of the
tests, plans/2026-11-26-ty-checks-the-tests.md step 2.)
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import write_sprite_file
from src.apps.bitmappy.tests.test_bitmappy_film_strip_drop_png import install_mouse_position

from glitchygames import events
from glitchygames.checks import required
from glitchygames.sprites import AnimatedSprite

if TYPE_CHECKING:
    from bitmappy.editor import BitmapEditorScene

# Test constants to avoid magic values
TEST_SIZE_64 = 64
TEST_COLOR_COUNT = 100
TEST_SIZE_32 = 32
TEST_SIZE_1024 = 1024

# The images are the editor's canvas size, so a conversion keeps every pixel
PNG_SIZE = 32
PNG_BLUE = (0, 0, 255)
PNG_RED = (255, 0, 0)
MAGENTA = (255, 0, 255)
TRANSPARENT_CORNER = pygame.Rect(0, 0, 2, 2)
# The prompt the AI text box shows for a sprite without a description
DEFAULT_PROMPT = 'Enter a description of the sprite you want to create:'


def blue_left_red_right_surface() -> pygame.Surface:
    """Draw an image the canvas's size, blue on the left half and red on the right half.

    Returns:
        pygame.Surface: The image, with an alpha channel.

    """
    surface = pygame.Surface((PNG_SIZE, PNG_SIZE), pygame.SRCALPHA)
    surface.fill((*PNG_RED, 255))
    surface.fill((*PNG_BLUE, 255), pygame.Rect(0, 0, PNG_SIZE // 2, PNG_SIZE))
    return surface


def write_blue_red_png(directory: Path) -> Path:
    """Save the blue and red image as a PNG.

    Returns:
        Path: The file.

    """
    png_path = directory / 'blue_red.png'
    pygame.image.save(blue_left_red_right_surface(), str(png_path))
    return png_path


def first_row_colors(sprite: AnimatedSprite) -> list[tuple[int, int, int]]:
    """The RGB colors of the first row of a sprite's first frame.

    Returns:
        list[tuple[int, int, int]]: Left to right.

    """
    frame = next(iter(sprite.animations.values()))[0]
    width = frame.get_size()[0]
    return [(pixel[0], pixel[1], pixel[2]) for pixel in frame.get_pixel_data()[:width]]


BLUE_RED_ROW = [PNG_BLUE] * (PNG_SIZE // 2) + [PNG_RED] * (PNG_SIZE // 2)


def decode_converted_sprite(toml_path: str) -> list[list[tuple[int, int, int]]]:
    """Decode a converted sprite's pixels back into colours.

    Returns:
        list[list[tuple[int, int, int]]]: The colour of every pixel, row by row.

    """
    toml_data = tomllib.loads(Path(toml_path).read_text(encoding='utf-8'))
    glyph_colors = {
        glyph: (color['red'], color['green'], color['blue'])
        for glyph, color in toml_data['colors'].items()
    }
    return [
        [glyph_colors[glyph] for glyph in row] for row in toml_data['sprite']['pixels'].splitlines()
    ]


class TestPNGLoading:
    """The canvas's file load: a PNG is converted first, any other file is loaded as it is."""

    def test_detect_png_file_in_load_function(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """A PNG is converted through the editor's file manager and loads as its pixels."""
        loaded = bitmap_editor.canvas._load_sprite_from_file(str(write_blue_red_png(tmp_path)))

        assert first_row_colors(loaded) == BLUE_RED_ROW
        assert (tmp_path / 'blue_red.toml').exists()

    def test_png_conversion_failure_handling(
        self, bitmap_editor: BitmapEditorScene, tmp_path, mocker
    ):
        """A conversion that fails (injected) is refused with a ValueError, nothing loaded."""
        mocker.patch.object(bitmap_editor._file_io, '_convert_png_to_bitmappy', return_value=None)

        with pytest.raises(ValueError, match='Failed to convert PNG to bitmappy format'):
            bitmap_editor.canvas._load_sprite_from_file(str(write_blue_red_png(tmp_path)))

    def test_non_png_files_passthrough(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """A sprite file is loaded as it is: its animations and frames, unconverted."""
        sprite_file = write_sprite_file(directory=tmp_path, frame_counts={'walk': 2, 'run': 1})

        loaded = bitmap_editor.canvas._load_sprite_from_file(str(sprite_file))

        assert {name: len(frames) for name, frames in loaded.animations.items()} == {
            'walk': 2,
            'run': 1,
        }
        assert sorted(path.name for path in tmp_path.iterdir()) == [sprite_file.name]


class TestTOMLConstruction:
    """Test TOML construction with preserved formatting, through the editor's AI manager."""

    @pytest.fixture(autouse=True)
    def ai_manager(self, bitmap_editor: BitmapEditorScene):
        """The real editor's AI manager."""
        self.ai = bitmap_editor._ai_integration

    def test_construct_toml_with_sprite_section(self):
        """Test TOML construction with sprite section."""
        data = {
            'sprite': {
                'name': 'test_sprite',
                'description': 'A test sprite',
                'pixels': 'ABC\nDEF\nGHI\n',
            },
        }

        result = self.ai._construct_toml_with_preserved_formatting(data)

        # Check that the TOML is properly formatted
        assert '[sprite]' in result
        assert 'name = "test_sprite"' in result
        assert 'description = """A test sprite"""' in result
        assert 'pixels = """' in result
        assert 'ABC\nDEF\nGHI\n' in result
        assert '"""' in result

    def test_construct_toml_with_animation_section(self):
        """Test TOML construction with animation section."""
        data = {
            'animation': [
                {
                    'namespace': 'test_anim',
                    'frame_interval': 100,
                    'loop': True,
                    'frame': [{'frame_index': 0, 'pixels': 'ABC\nDEF\nGHI\n'}],
                },
            ],
        }

        result = self.ai._construct_toml_with_preserved_formatting(data)

        # Check animation structure
        assert '[[animation]]' in result
        assert 'namespace = "test_anim"' in result
        assert 'frame_interval = 100' in result
        assert 'loop = true' in result

        # Check frame structure
        assert '[[animation.frame]]' in result
        assert 'frame_index = 0' in result
        assert 'pixels = """' in result
        assert 'ABC\nDEF\nGHI\n' in result

    def test_construct_toml_with_colors_section(self):
        """Test TOML construction with colors section."""
        data = {
            'colors': {
                'A': {'red': 255, 'green': 0, 'blue': 0},
                'B': {'red': 0, 'green': 255, 'blue': 0},
            },
        }

        result = self.ai._construct_toml_with_preserved_formatting(data)

        # Check colors structure
        assert '[colors]' in result
        assert '[colors."A"]' in result
        assert 'red = 255' in result
        assert 'green = 0' in result
        assert 'blue = 0' in result
        assert '[colors."B"]' in result

    def test_construct_toml_preserves_newlines(self):
        """Test that TOML construction preserves actual newlines in pixel data."""
        data = {'sprite': {'name': 'test', 'pixels': 'ABC\nDEF\nGHI\n'}}

        result = self.ai._construct_toml_with_preserved_formatting(data)

        # Check that actual newlines are preserved (not escaped)
        assert 'ABC\nDEF\nGHI\n' in result
        assert 'ABC\\nDEF\\nGHI\\n' not in result


class TestPNGConversionIntegration:
    """Integration tests for PNG conversion, run on real PNG files by the editor's file manager."""

    def test_png_conversion_generates_valid_toml(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """Test that PNG conversion writes a TOML sprite that decodes to the PNG's pixels."""
        png_path = write_blue_red_png(tmp_path)

        result = bitmap_editor._file_io._convert_png_to_bitmappy(str(png_path))

        assert result == str(tmp_path / 'blue_red.toml')
        content = Path(result).read_text(encoding='utf-8')
        # The pixels keep real newlines in a multi-line string, never escaped ones
        assert 'pixels = """' in content
        assert '\\n' not in content
        assert decode_converted_sprite(result) == [BLUE_RED_ROW] * PNG_SIZE

    def test_png_conversion_handles_transparency(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """Test that transparent PNG pixels become the magenta transparency key (BUGS.md #92)."""
        surface = blue_left_red_right_surface()
        surface.fill((0, 0, 0, 0), TRANSPARENT_CORNER)
        png_path = tmp_path / 'transparent_corner.png'
        pygame.image.save(surface, str(png_path))

        result = bitmap_editor._file_io._convert_png_to_bitmappy(str(png_path))

        assert result is not None
        decoded_pixels = decode_converted_sprite(result)
        for row_index in range(TRANSPARENT_CORNER.height):
            for column_index in range(TRANSPARENT_CORNER.width):
                assert decoded_pixels[row_index][column_index] == MAGENTA


def drop_on_the_canvas(editor: BitmapEditorScene, path: Path) -> None:
    """Drop a file with the mouse over the canvas, as the window delivers it."""
    canvas_rect = required(editor.canvas.rect, what="the canvas's rect")
    install_mouse_position((int(canvas_rect.centerx), int(canvas_rect.centery)))
    editor.on_drop_file_event(events.DropFileEvent(pygame.DROPFILE, file=str(path)))


class TestDragAndDropPNG:
    """Test PNG drag and drop onto the real editor's canvas."""

    def test_drag_drop_png_file(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """A PNG dropped on the canvas is converted and becomes the canvas's sprite."""
        drop_on_the_canvas(bitmap_editor, write_blue_red_png(tmp_path))

        assert first_row_colors(bitmap_editor.canvas.animated_sprite) == BLUE_RED_ROW

    def test_drag_drop_non_png_file(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """A file neither PNG nor sprite dropped on the canvas is ignored: nothing is converted."""
        text_file = tmp_path / 'notes.txt'
        text_file.write_text('Not a PNG file', encoding='utf-8')
        sprite_before = bitmap_editor.canvas.animated_sprite

        drop_on_the_canvas(bitmap_editor, text_file)

        assert bitmap_editor.canvas.animated_sprite is sprite_before
        assert sorted(path.name for path in tmp_path.iterdir()) == ['notes.txt']


def hundred_colour_pixels() -> list[tuple[int, ...]]:
    """Build 32x32 pixels cycling through 100 distinct RGB colours.

    Returns:
        list[tuple[int, ...]]: The pixels, row by row.

    """
    pixels: list[tuple[int, ...]] = []
    for pixel_index in range(32 * 32):
        color_index = pixel_index % 100
        pixels.append(((color_index * 2) % 256, (color_index * 3) % 256, (color_index * 5) % 256))
    return pixels


class TestColorQuantization:
    """Test the frame TOML the AI is trained on, through the real editor's AIManager."""

    @pytest.fixture(autouse=True)
    def setup_scene(self, bitmap_editor: BitmapEditorScene):
        """The real editor, its 32x32 canvas painted in 100 colours, and its AI manager."""
        bitmap_editor.canvas.pixels = hundred_colour_pixels()
        self.ai = bitmap_editor._ai_integration

    def test_generate_frame_toml_without_quantization(self):
        """Without quantization, a frame of few colours keeps every colour and every pixel."""
        ten_colours = [(index * 2, index * 3, index * 5) for index in range(10)]
        pixels = (ten_colours * 103)[: 32 * 32]

        toml_content = self.ai._generate_frame_toml_content(
            pixels,
            force_single_char_glyphs=False,
        )

        data = tomllib.loads(toml_content)
        assert data['sprite']['name'] == 'current_frame'
        # The key is declared beside the colours
        colours = {
            (color['red'], color['green'], color['blue'])
            for glyph, color in data['colors'].items()
            if glyph != '█'
        }
        assert colours == set(ten_colours)
        rows = data['sprite']['pixels'].strip().split('\n')
        assert len(rows) == TEST_SIZE_32
        glyph_colours = {
            glyph: (color['red'], color['green'], color['blue'])
            for glyph, color in data['colors'].items()
        }
        assert [glyph_colours[glyph] for glyph in rows[0]] == pixels[:32]

    def test_generate_frame_toml_without_quantization_many_colours_is_valid_toml(self):
        """Without quantization, every one of the 100 colours gets its own glyph in valid TOML."""
        toml_content = self.ai._generate_frame_toml_content(
            hundred_colour_pixels(),
            force_single_char_glyphs=False,
        )

        data = tomllib.loads(toml_content)
        # More than the 64 core glyphs: the list is longer, so no two colors share a glyph
        assert len(data['colors']) == TEST_COLOR_COUNT + 1  # and the key
        # Every glyph the pixels use has a color table
        used_glyphs = set(data['sprite']['pixels'].replace('\n', ''))
        assert used_glyphs <= set(data['colors'])

    def test_generate_frame_toml_with_quantization(self):
        """With quantization, 100 colours become at most 64 single-character glyphs."""
        toml_content = self.ai._generate_frame_toml_content(
            hundred_colour_pixels(),
            force_single_char_glyphs=True,
        )

        data = tomllib.loads(toml_content)
        assert 1 < len(data['colors']) <= TEST_SIZE_64
        assert all(len(glyph) == 1 for glyph in data['colors'])
        rows = data['sprite']['pixels'].strip().split('\n')
        assert len(rows) == TEST_SIZE_32
        assert all(len(row) == TEST_SIZE_32 for row in rows)
        assert set(''.join(rows)) <= set(data['colors'])

    def test_save_current_frame_to_temp_toml_uses_quantization(self):
        """The frame saved for AI training is quantized to single-character glyphs."""
        temp_path = self.ai._save_current_frame_to_temp_toml()

        assert temp_path is not None
        try:
            data = tomllib.loads(Path(temp_path).read_text(encoding='utf-8'))
        finally:
            Path(temp_path).unlink(missing_ok=True)
        assert len(data['colors']) <= TEST_SIZE_64
        assert all(len(glyph) == 1 for glyph in data['colors'])

    def test_color_quantization_preserves_most_common_colors(self):
        """Quantization keeps the colour most of the frame is painted in."""
        common_color = (255, 0, 0)
        rare_colors = [(index, index, index) for index in range(1, 100)]
        pixels = ([common_color] * 1000 + rare_colors)[:TEST_SIZE_1024]

        toml_content = self.ai._generate_frame_toml_content(
            pixels,
            force_single_char_glyphs=True,
        )

        data = tomllib.loads(toml_content)
        assert {'red': 255, 'green': 0, 'blue': 0} in data['colors'].values()
        assert len(data['colors']) <= TEST_SIZE_64

    def test_color_quantization_handles_edge_cases(self):
        """A single-colour frame produces exactly one colour."""
        single_color_pixels = cast('list[tuple[int, ...]]', [(255, 0, 0)] * (32 * 32))

        toml_content = self.ai._generate_frame_toml_content(
            single_color_pixels,
            force_single_char_glyphs=True,
        )

        data = tomllib.loads(toml_content)
        assert list(data['colors'].values()) == [
            {'red': 255, 'green': 0, 'blue': 0},
            {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        ]

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error generating frame TOML'
    )
    def test_color_quantization_with_integer_pixels(self):
        """Integer-packed RGB pixels are not a canvas pixel format: no TOML is produced.

        The canvas always holds colour tuples; packed integers fail while collecting the
        colours, which is logged, and the result is an empty string.
        """
        pixels = [
            (((index * 2) % 256) << 16) | (((index * 3) % 256) << 8) | ((index * 5) % 256)
            for index in range(32 * 32)
        ]

        toml_content = self.ai._generate_frame_toml_content(
            pixels,  # type: ignore[arg-type]
            force_single_char_glyphs=True,
        )

        assert not toml_content


def write_described_sprite(directory: Path, description: str) -> Path:
    """Write a small sprite file with this description, through the engine's writer.

    Returns:
        Path: The file.

    """
    sprite_file = write_sprite_file(directory=directory, frame_counts={'idle': 1})
    text = sprite_file.read_text(encoding='utf-8')
    # The descriptions used here hold no quote or backslash, so a basic string writes them as is
    described = text.replace('[sprite]\n', f'[sprite]\ndescription = "{description}"\n', 1)
    sprite_file.write_text(described, encoding='utf-8')
    return sprite_file


class TestDescriptionFeature:
    """A sprite's description: read from its file, and shown in the AI text box when it loads."""

    def test_description_loading_from_toml(self, tmp_path):
        """The engine's loader reads the description from the file."""
        sprite_file = write_described_sprite(tmp_path, 'A test sprite with a description')

        sprite = AnimatedSprite(str(sprite_file))

        assert sprite.description == 'A test sprite with a description'

    def test_description_display_in_ai_textbox(self, bitmap_editor: BitmapEditorScene, tmp_path):
        """Opening a described sprite shows its description in the AI text box."""
        bitmap_editor.load_opened_file(
            write_described_sprite(tmp_path, 'A test sprite description')
        )

        assert bitmap_editor.debug_text.text == 'A test sprite description'

    def test_empty_description_falls_back_to_default(
        self, bitmap_editor: BitmapEditorScene, tmp_path
    ):
        """An empty description shows the default prompt."""
        bitmap_editor.debug_text.text = 'something else'

        bitmap_editor.load_opened_file(write_described_sprite(tmp_path, ''))

        assert bitmap_editor.debug_text.text == DEFAULT_PROMPT

    def test_whitespace_only_description_falls_back_to_default(
        self, bitmap_editor: BitmapEditorScene, tmp_path
    ):
        """A description of only spaces shows the default prompt."""
        bitmap_editor.debug_text.text = 'something else'

        bitmap_editor.load_opened_file(write_described_sprite(tmp_path, '   '))

        assert bitmap_editor.debug_text.text == DEFAULT_PROMPT
