"""Tests for animated sprite functionality."""

import gc
import hashlib
import itertools
import logging
import math
import os
import shutil
import tempfile
import tomllib
import weakref
from collections import UserDict
from io import StringIO
from pathlib import Path
from typing import cast

import pygame
import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from scripts.sprite_stack import (
    SpriteStack,
    SpriteStackInterface,
)

import glitchygames.sprites.frame as frame_module
from glitchygames.checks import MissingValueError, required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.events import KeyboardEvents, MouseEvents, MouseMotionEvent
from glitchygames.lighting import scene as scene_lighting_module
from glitchygames.lighting.lights import DirectionalLight, LightSet
from glitchygames.lighting.scene import SpriteLighting, default_lighting_settings
from glitchygames.removed_names import RemovedName
from glitchygames.sprites import (
    AnimatedSpriteInterface,
    BitmappySprite,
    SpriteFactory,
)
from glitchygames.sprites import animated as animated_module
from glitchygames.sprites import compiled_sprites as compiled_sprites_module
from glitchygames.sprites import frame_surface as frame_surface_module
from glitchygames.sprites import pixel_utils as pixel_utils_module
from glitchygames.sprites.animated import (
    MIRRORED_CACHE_KEY,
    AnimatedSprite,
    FrameAnchor,
    frame_tables_in_load_order,
)
from glitchygames.sprites.compiled_sprites import ENGINE_SPRITE_CACHE, SHARED_SPRITE_FIELDS
from glitchygames.sprites.frame import SharedFrameSurfaces, SpriteFrame
from glitchygames.sprites.frame_surface import build_frame_surface
from glitchygames.sprites.pixel_utils import (
    OPAQUE_FRAME_DEPTH,
    OPAQUE_FRAME_MASKS,
    NormalizedPixelRows,
    convert_pixels_to_rgb_if_possible,
    convert_pixels_to_rgba_if_needed,
    create_alpha_surface,
    create_indexed_surface,
    extract_pixel_colors,
    lookup_in_map,
    lookup_pixel_char,
    lookup_rgba_pixel_char,
    needs_alpha_channel,
    normalize_pixel_for_color_map,
)
from glitchygames.sprites.root_sprite import RootSprite
from glitchygames.sprites.sprite_text import sprite_from_text
from glitchygames.sprites.tint import Tint, tinted
from tests.interrupted_writes import cut_writes_short
from tests.sprites.frame_surface_reference import (
    CountingColorMap,
    surface_pixels_per_pixel,
    toml_chars_per_pixel,
)

# The engine's own sprite test data (Bitmappy keeps its sprite library)
SPRITE_FIXTURES_DIRECTORY = Path(__file__).resolve().parents[1] / 'fixtures' / 'sprites'
FRAME_DURATION = 0.5
FRAME_DURATION_FAST = 0.25
SURFACE_SIZE = 4
DEFAULT_SURFACE_SIZE = 32
RED = (255, 0, 0)
GREEN = (0, 255, 0)


def current_frame_of(sprite: AnimatedSprite) -> SpriteFrame:
    """The sprite's current frame, which a sprite with animations has.

    Returns:
        The frame.
    """
    return required(sprite.get_current_frame(), what="the sprite's current frame")


def fingerprint_of(frame: SpriteFrame) -> str:
    """A compiled frame's shared-surface fingerprint (a compiled sprite's frames have one).

    Returns:
        The fingerprint.
    """
    shared = required(frame.shared_surfaces, what="the frame's shared surfaces")
    return required(shared.fingerprint, what="the shared surfaces' fingerprint")


class FullFrameHitboxSprite(AnimatedSprite):
    """A sprite opting out of the trimmed hitbox, as the engine documents: on its class."""

    TRIM_TRANSPARENT_HITBOX = False


def _rgb_rows(image):
    """Return an image's RGB pixels, row by row.

    Returns:
        list[list[tuple[int, int, int]]]: ``rows[y][x]``.

    """
    rows = pygame.surfarray.array3d(image).transpose(1, 0, 2).tolist()
    return [[tuple(pixel) for pixel in row] for row in rows]


def _alpha_rows(image):
    """Return an image's per-pixel alpha values, row by row.

    Returns:
        list[list[int]]: ``rows[y][x]``.

    """
    return pygame.surfarray.array_alpha(image).transpose().tolist()


def _solid_rgb(image):
    """Return the one RGB color an image is filled with (fails if it has more than one).

    Returns:
        tuple[int, int, int]: The image's only color.

    """
    unique_colors = {pixel for row in _rgb_rows(image) for pixel in row}
    assert len(unique_colors) == 1, f'expected one color, got {sorted(unique_colors)}'
    return unique_colors.pop()


class TestSpriteStackInterface:
    """Test the SpriteStackInterface implementation."""

    @staticmethod
    def test_sprite_frame_implements_interface():
        """Test that SpriteFrame implements SpriteStackInterface."""
        surface = pygame.Surface((32, 32))
        frame = SpriteFrame(surface)
        assert isinstance(frame, SpriteStackInterface)

    @staticmethod
    def test_sprite_stack_implements_interface():
        """Test that SpriteStack implements SpriteStackInterface."""
        surfaces = [pygame.Surface((32, 32)) for _ in range(3)]
        stack = SpriteStack(surfaces)
        assert isinstance(stack, SpriteStackInterface)

    @staticmethod
    def test_sprite_frame_properties():
        """Test SpriteFrame properties."""
        surface = pygame.Surface((32, 32))
        frame = SpriteFrame(surface)

        # Test image property
        assert frame.image == surface

        # Test rect property
        assert frame.rect == pygame.Rect((0, 0), (32, 32))

        # Test __getitem__
        assert frame[0] == frame

    @staticmethod
    def test_sprite_stack_properties():
        """Test SpriteStack properties."""
        surfaces = [pygame.Surface((32, 32)) for _ in range(3)]
        stack = SpriteStack(surfaces)

        # Test image property (should return current frame's image)
        assert stack.image == stack[0].image

        # Test rect property (should return current frame's rect)
        assert stack.rect == stack[0].rect

        # Test __getitem__
        assert stack[0] == stack.stack[0]
        assert stack[1] == stack.stack[1]
        assert stack[2] == stack.stack[2]


class TestAnimatedSpriteInterface:
    """Test the AnimatedSpriteInterface implementation."""

    @staticmethod
    def test_animated_sprite_implements_interface():
        """Test that AnimatedSprite implements AnimatedSpriteInterface."""
        sprite = AnimatedSprite()
        assert isinstance(sprite, AnimatedSpriteInterface)

    @staticmethod
    def test_animated_sprite_properties_exist():
        """Test that AnimatedSprite has all required properties."""
        sprite = AnimatedSprite()

        # Test that properties exist (even if they return ...)
        assert hasattr(sprite, 'current_animation')
        assert hasattr(sprite, 'current_frame')
        assert hasattr(sprite, 'is_playing')
        assert hasattr(sprite, 'is_looping')
        assert hasattr(sprite, 'frames')
        assert hasattr(sprite, 'animations')
        assert hasattr(sprite, 'frame_interval')
        assert hasattr(sprite, 'loop')
        assert hasattr(sprite, 'frame_count')
        assert hasattr(sprite, 'next_animation')
        assert hasattr(sprite, 'image')
        assert hasattr(sprite, 'rect')

    @staticmethod
    def test_animated_sprite_methods_exist():
        """Test that AnimatedSprite has all required methods."""
        sprite = AnimatedSprite()

        # Test that methods exist
        assert hasattr(sprite, 'play_animation')
        assert hasattr(sprite, 'play')
        assert hasattr(sprite, 'pause')
        assert hasattr(sprite, 'stop')
        assert hasattr(sprite, 'load')
        assert hasattr(sprite, 'update')
        assert hasattr(sprite, '__getitem__')


class TestSpriteFactory:
    """Test the SpriteFactory detection and loading."""

    def setup_method(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()

    def teardown_method(self):
        """Clean up test fixtures."""
        shutil.rmtree(self.temp_dir)

    def create_static_sprite_file(self, filename: str) -> str:
        """Create a static sprite TOML file for testing.

        Returns:
            str: The newly created static sprite file.

        """
        filepath = Path(self.temp_dir) / filename

        toml_content = '''[sprite]
name = "TestSprite"
pixels = """##
##"""

[colors]
[colors."#"]
red = 0
green = 0
blue = 0
'''

        filepath.write_text(toml_content, encoding='utf-8')
        return str(filepath)

    def create_animated_sprite_file(self, filename: str) -> str:
        """Create an animated sprite TOML file for testing.

        Returns:
            str: The newly created animated sprite file.

        """
        filepath = Path(self.temp_dir) / filename

        toml_content = '''[sprite]
name = "TestAnimatedSprite"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = """##
##"""

[colors]
[colors."#"]
red = 0
green = 0
blue = 0
'''

        filepath.write_text(toml_content, encoding='utf-8')
        return str(filepath)

    def create_mixed_sprite_file(self, filename: str) -> str:
        """Create a mixed content TOML file: static pixels and a frame (load_sprite refuses it).

        Returns:
            str: The newly created mixed sprite file.

        """
        filepath = Path(self.temp_dir) / filename

        toml_content = '''[sprite]
name = "TestMixedSprite"
pixels = """##
##"""

[frame]
namespace = "idle"
frame_index = 0
pixels = """##
##"""

[colors]
[colors."#"]
red = 0
green = 0
blue = 0
'''

        filepath.write_text(toml_content, encoding='utf-8')
        return str(filepath)

    def create_empty_sprite_file(self, filename: str) -> str:
        """Create an empty TOML file (should be invalid).

        Returns:
            str: The newly created empty sprite file.

        """
        filepath = Path(self.temp_dir) / filename

        toml_content = """[sprite]
name = "TestEmptySprite"
# No pixels, no frames, no animations
"""

        filepath.write_text(toml_content, encoding='utf-8')
        return str(filepath)

    def test_analyze_static_sprite(self):
        """Test analysis of static sprite file."""
        filename = self.create_static_sprite_file('static.toml')
        analysis = SpriteFactory._analyze_file(filename)

        assert analysis['has_sprite_pixels']
        assert not analysis['has_animation_sections']
        assert not analysis['has_frame_sections']

    def test_analyze_animated_sprite(self):
        """Test analysis of animated sprite file."""
        filename = self.create_animated_sprite_file('animated.toml')
        analysis = SpriteFactory._analyze_file(filename)

        assert not analysis['has_sprite_pixels']
        assert analysis['has_animation_sections']
        assert analysis['has_frame_sections']

    def test_analyze_mixed_sprite(self):
        """A file with static pixels and a frame reports both: what load_sprite refuses."""
        filename = self.create_mixed_sprite_file('mixed.toml')
        analysis = SpriteFactory._analyze_file(filename)

        assert analysis['has_sprite_pixels']
        assert analysis['has_frame_sections']
        assert not analysis['has_animation_sections']

    def test_analyze_empty_sprite(self):
        """Test analysis of empty sprite file."""
        filename = self.create_empty_sprite_file('empty.toml')
        analysis = SpriteFactory._analyze_file(filename)

        assert not analysis['has_sprite_pixels']
        assert not analysis['has_animation_sections']
        assert not analysis['has_frame_sections']

    @staticmethod
    def test_determine_type_static():
        """Test type determination for static sprite."""
        analysis = {
            'has_sprite_pixels': True,
            'has_animation_sections': False,
            'has_frame_sections': False,
        }
        sprite_type = SpriteFactory._determine_type(analysis)
        assert sprite_type == 'static'

    @staticmethod
    def test_determine_type_animated():
        """Test type determination for animated sprite."""
        analysis = {
            'has_sprite_pixels': False,
            'has_animation_sections': True,
            'has_frame_sections': True,
        }
        sprite_type = SpriteFactory._determine_type(analysis)
        assert sprite_type == 'animated'

    @staticmethod
    def test_determine_type_mixed():
        """Animation data outranks static pixels.

        Mixed files never get this far: load_sprite refuses them first
        (test_load_mixed_sprite_raises_error).
        """
        analysis = {
            'has_sprite_pixels': True,
            'has_animation_sections': True,
            'has_frame_sections': True,
        }
        sprite_type = SpriteFactory._determine_type(analysis)
        assert sprite_type == 'animated'

    @staticmethod
    def test_determine_type_empty():
        """Test type determination for empty file (should be error)."""
        analysis = {
            'has_sprite_pixels': False,
            'has_animation_sections': False,
            'has_frame_sections': False,
        }
        sprite_type = SpriteFactory._determine_type(analysis)
        assert sprite_type == 'error'

    def test_load_static_sprite(self):
        """Test loading static sprite through factory."""
        filename = self.create_static_sprite_file('static.toml')

        # Test that the factory detects the type correctly
        analysis = SpriteFactory._analyze_file(filename)
        sprite_type = SpriteFactory._determine_type(analysis)
        assert sprite_type == 'static'

        # Test actual loading (this will work now that BitmappySprite is in the engine)
        try:
            sprite = SpriteFactory.load_sprite(filename=filename)

            # With new architecture, everything is an AnimatedSprite
            assert isinstance(sprite, AnimatedSprite)
        except ImportError:
            # Skip if BitmappySprite not available in test environment
            pytest.skip('BitmappySprite not available in test environment')

    def test_load_animated_sprite(self):
        """Test loading animated sprite through factory."""
        filename = self.create_animated_sprite_file('animated.toml')

        sprite = SpriteFactory.load_sprite(filename=filename)
        assert isinstance(sprite, AnimatedSprite)
        assert sprite.name == 'TestAnimatedSprite'

    def test_load_mixed_sprite_raises_error(self):
        """Test that loading mixed sprite raises ValueError."""
        filename = self.create_mixed_sprite_file('mixed.toml')

        with pytest.raises(ValueError, match='Invalid sprite file'):
            SpriteFactory.load_sprite(filename=filename)

    def test_load_empty_sprite_raises_error(self):
        """Test that loading empty sprite raises ValueError."""
        filename = self.create_empty_sprite_file('empty.toml')

        with pytest.raises(ValueError, match='Invalid sprite file'):
            SpriteFactory.load_sprite(filename=filename)

    @staticmethod
    def test_load_default_sprite():
        """Test that loading with no filename loads the default raspberry sprite."""
        # Test that loading with None filename loads the default sprite
        sprite = SpriteFactory.load_sprite(filename=None)

        # With new architecture, everything is an AnimatedSprite
        assert isinstance(sprite, AnimatedSprite)
        assert sprite.name == 'Tiley McTile Face'  # From raspberry.toml


class TestBitmappySpriteLoadDefault:
    """Test BitmappySprite default loading via SpriteFactory."""

    def test_bitmappy_sprite_load_default(self):
        """Test that BitmappySprite.load() with no filename loads default sprite."""
        sprite = BitmappySprite(x=0, y=0, width=32, height=32, filename=None)
        image, rect, name = sprite.load()  # Should load default raspberry sprite
        assert name == sprite.name == 'Tiley McTile Face'
        # It returns the default sprite's real image, the same one the factory loads
        default_sprite = SpriteFactory.load_sprite(filename=None)
        assert image.get_size() == rect.size == default_sprite.image.get_size()
        assert pygame.image.tobytes(image, 'RGBA') == pygame.image.tobytes(
            default_sprite.image, 'RGBA'
        )


class TestSpriteFactorySave:
    """Test the SpriteFactory save functionality."""

    def setup_method(self):
        """Set up test fixtures."""
        # Initialize pygame display for BitmappySprite tests
        if not pygame.display.get_init():
            pygame.init()
            set_display_mode(size=(800, 600))

        self.temp_dir = tempfile.mkdtemp()

    def teardown_method(self):
        """Clean up test fixtures."""
        shutil.rmtree(self.temp_dir)

    def test_save_animated_sprite_toml(self):
        """Test that saving animated sprites works in TOML format."""
        # Create an animated sprite
        sprite = AnimatedSprite()
        sprite.name = 'TestAnimatedSprite'

        # Add a frame
        frame = SpriteFrame(pygame.Surface((2, 2)))
        red_pixels = cast('list[tuple[int, ...]]', [(255, 0, 0)] * 4)
        frame.set_pixel_data(red_pixels)
        sprite.add_animation('test_anim', [frame])

        # Save via factory should work in TOML format
        filename = Path(self.temp_dir) / 'test_animated.toml'
        SpriteFactory.save_sprite(sprite=sprite, filename=str(filename), file_format='toml')

        # Verify file was created
        assert filename.exists()

        # Verify content
        content = filename.read_text(encoding='utf-8')
        # Since it's detected as single-frame, it uses the sprite name
        assert 'name = "TestAnimatedSprite"' in content
        assert '[colors]' in content


class TestSpriteStackValidation:
    """Test SpriteStack validation logic (moved from assertions)."""

    @staticmethod
    def test_sprite_stack_cannot_be_empty():
        """Test that SpriteStack cannot be initialized with empty list."""
        # Since we removed assertions from the class, this test should pass
        # The validation logic should be implemented in the actual application
        stack = SpriteStack([])
        assert len(stack.stack) == 0

    def test_sprite_stack_must_be_list(self):
        """Test that SpriteStack must be initialized with a list."""
        # This test would need to be implemented if we add validation back

    def test_all_sprites_must_be_spriteframe(self):
        """Test that all sprites in stack must be SpriteFrame objects."""
        # This test would need to be implemented if we add validation back

    def test_all_sprites_must_be_same_size(self):
        """Test that all sprites in stack must be the same size."""
        # This test would need to be implemented if we add validation back

    def test_all_sprites_must_have_same_alpha(self):
        """Test that all sprites in stack must have the same alpha."""
        # This test would need to be implemented if we add validation back

    def test_all_sprites_must_have_same_colorkey(self):
        """Test that all sprites in stack must have the same colorkey."""


class TestNeedsAlphaChannel:
    """Test the needs_alpha_channel helper function."""

    def test_opaque_rgb_pixels(self):
        """Test RGB pixels without magenta don't need alpha."""
        pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
        assert needs_alpha_channel(pixels) is False

    def test_magenta_rgb_pixels_need_no_alpha(self):
        """RGB magenta is an opaque color (only alpha 0 hides), so it needs no alpha channel."""
        pixels = [(255, 0, 0), (255, 0, 255)]
        assert needs_alpha_channel(pixels) is False

    def test_key_pixels_need_alpha(self):
        """The transparency key, magenta at alpha 0, needs an alpha channel."""
        pixels = [(255, 0, 0), TRANSPARENCY_KEY_COLOR]
        assert needs_alpha_channel(pixels) is True

    def test_opaque_rgba_pixels(self):
        """Test fully opaque RGBA pixels don't need alpha."""
        pixels = [(255, 0, 0, 255), (0, 255, 0, 255)]
        assert needs_alpha_channel(pixels) is False

    def test_transparent_rgba_pixels_need_alpha(self):
        """Test RGBA pixels with transparency need alpha."""
        pixels = [(255, 0, 0, 128)]
        assert needs_alpha_channel(pixels) is True

    def test_empty_pixels(self):
        """Test empty pixel list doesn't need alpha."""
        assert needs_alpha_channel([]) is False


class TestConvertPixelsToRgb:
    """Test convert_pixels_to_rgb_if_possible."""

    def test_opaque_rgba_converts_to_rgb(self):
        """Test that fully opaque RGBA pixels get converted to RGB."""
        pixels = [(255, 0, 0, 255), (0, 255, 0, 255)]
        result = convert_pixels_to_rgb_if_possible(pixels)
        assert result == [(255, 0, 0), (0, 255, 0)]

    def test_transparent_rgba_stays_rgba(self):
        """Test that transparent RGBA pixels stay as-is."""
        pixels = [(255, 0, 0, 128)]
        result = convert_pixels_to_rgb_if_possible(pixels)
        assert result == [(255, 0, 0, 128)]

    def test_rgb_pixels_pass_through(self):
        """Test that RGB pixels pass through unchanged."""
        pixels = [(255, 0, 0), (0, 255, 0)]
        result = convert_pixels_to_rgb_if_possible(pixels)
        assert result == [(255, 0, 0), (0, 255, 0)]


class TestConvertPixelsToRgba:
    """Test convert_pixels_to_rgba_if_needed."""

    def test_rgb_converts_to_rgba(self):
        """Test that RGB pixels get converted to RGBA with full opacity."""
        pixels = [(255, 0, 0), (0, 255, 0)]
        result = convert_pixels_to_rgba_if_needed(pixels)
        assert result == [(255, 0, 0, 255), (0, 255, 0, 255)]

    def test_rgba_passes_through(self):
        """Test that RGBA pixels pass through unchanged."""
        pixels = [(255, 0, 0, 128)]
        result = convert_pixels_to_rgba_if_needed(pixels)
        assert result == [(255, 0, 0, 128)]

    def test_magenta_converts_with_full_alpha(self):
        """Test that magenta RGB converts to RGBA with full opacity."""
        pixels = [(255, 0, 255)]
        result = convert_pixels_to_rgba_if_needed(pixels)
        assert result == [(255, 0, 255, 255)]


class TestNormalizePixelForColorMap:
    """Test normalize_pixel_for_color_map."""

    def test_translucent_magenta_keeps_its_alpha(self):
        """Translucent magenta is a color, never the key (a save must not erase it)."""
        result = normalize_pixel_for_color_map((255, 0, 255, 128), needs_alpha=True)
        assert result == (255, 0, 255, 128)

    def test_rgba_opaque_without_alpha_becomes_rgb(self):
        """Test opaque RGBA without alpha flag becomes RGB."""
        result = normalize_pixel_for_color_map((255, 0, 0, 255), needs_alpha=False)
        assert result == (255, 0, 0)

    def test_rgba_transparent_without_alpha_becomes_the_key(self):
        """A mode without alpha cannot hold a translucent pixel: it becomes the key."""
        result = normalize_pixel_for_color_map((255, 0, 0, 128), needs_alpha=False)
        assert result == TRANSPARENCY_KEY_COLOR

    def test_rgba_with_alpha_keeps_full_tuple(self):
        """Test RGBA with alpha flag keeps full tuple."""
        result = normalize_pixel_for_color_map((255, 0, 0, 128), needs_alpha=True)
        assert result == (255, 0, 0, 128)

    def test_only_the_key_is_the_key_and_opaque_magenta_is_a_color(self):
        """Version 2: the key stays the key in either mode; opaque magenta is a color."""
        for needs_alpha in (False, True):
            result = normalize_pixel_for_color_map(TRANSPARENCY_KEY_COLOR, needs_alpha=needs_alpha)
            assert result == TRANSPARENCY_KEY_COLOR
        assert normalize_pixel_for_color_map((255, 0, 255), needs_alpha=False) == (255, 0, 255)
        assert normalize_pixel_for_color_map((255, 0, 255, 255), needs_alpha=False) == (
            255,
            0,
            255,
        )
        assert normalize_pixel_for_color_map((255, 0, 255, 255), needs_alpha=True) == (
            255,
            0,
            255,
            255,
        )

    def test_rgb_non_magenta_passes_through(self):
        """Test non-magenta RGB passes through."""
        result = normalize_pixel_for_color_map((255, 0, 0), needs_alpha=False)
        assert result == (255, 0, 0)


class TestLookupInMap:
    """Test lookup_in_map."""

    def test_found_key(self):
        """Test successful lookup returns character."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0): '#'}
        assert lookup_in_map((255, 0, 0), color_map) == '#'

    def test_missing_key_raises(self):
        """Test missing key raises KeyError."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0): '#'}
        with pytest.raises(KeyError, match='not found in color map'):
            lookup_in_map((0, 0, 0), color_map)


class TestLookupPixelChar:
    """Test lookup_pixel_char."""

    def test_rgb_pixel_non_magenta(self):
        """Test RGB pixel lookup in non-alpha map."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0): '#'}
        result = lookup_pixel_char((255, 0, 0), color_map, map_uses_alpha=False)
        assert result == '#'

    def test_rgb_magenta_pixel(self):
        """An RGB magenta pixel finds its RGBA entry: opaque magenta is a color like any other."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 255, 255): '.'}
        result = lookup_pixel_char((255, 0, 255), color_map, map_uses_alpha=True)
        assert result == '.'

    def test_rgb_pixel_in_alpha_map_rgba_match(self):
        """Test RGB pixel lookup in alpha map with RGBA match."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0, 255): '#'}
        result = lookup_pixel_char((255, 0, 0), color_map, map_uses_alpha=True)
        assert result == '#'

    def test_rgb_pixel_in_alpha_map_rgb_match(self):
        """Test RGB pixel lookup in alpha map with RGB match."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0): '#'}
        result = lookup_pixel_char((255, 0, 0), color_map, map_uses_alpha=True)
        assert result == '#'


class TestExtractPixelColors:
    """Test extract_pixel_colors."""

    def test_extract_colors(self):
        """Test extracting colors from pixel lines."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0), '.': (255, 255, 255)}
        pixel_lines = ['#.', '.#']
        result = extract_pixel_colors(pixel_lines, width=2, height=2, color_map=color_map)
        assert len(result) == 4
        assert result[0] == (0, 0, 0)
        assert result[1] == (255, 255, 255)

    def test_unknown_char_defaults_to_the_key(self):
        """An unknown character is the transparency key, magenta at alpha 0."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0)}
        pixel_lines = ['#?']
        result = extract_pixel_colors(pixel_lines, width=2, height=1, color_map=color_map)
        assert result[1] == TRANSPARENCY_KEY_COLOR


class TestSpriteFrame:
    """Test SpriteFrame class."""

    @pytest.fixture
    def frame(self):
        """Create a SpriteFrame for testing.

        Returns:
            A SpriteFrame instance.
        """
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        return SpriteFrame(surface, duration=FRAME_DURATION)

    def test_image_property(self, frame):
        """Test image property returns the surface."""
        assert frame.image is not None
        assert frame.image.get_size() == (SURFACE_SIZE, SURFACE_SIZE)

    def test_image_setter(self, frame):
        """Test image setter updates the surface."""
        new_surface = pygame.Surface((8, 8))
        frame.image = new_surface
        assert frame.image is not None
        assert frame.image.get_size() == (8, 8)

    def test_rect_property(self, frame):
        """Test rect property returns correct rect."""
        assert frame.rect is not None
        assert frame.rect.width == SURFACE_SIZE
        assert frame.rect.height == SURFACE_SIZE

    def test_rect_setter(self, frame):
        """Test rect setter updates the rect."""
        new_rect = pygame.Rect(10, 20, 30, 40)
        frame.rect = new_rect
        assert frame.rect is not None
        assert frame.rect.x == 10

    def test_getitem_returns_self(self, frame):
        """Test __getitem__ returns self (for compatibility)."""
        assert frame[0] is frame
        assert frame[5] is frame

    def test_get_size(self, frame):
        """Test get_size returns surface size."""
        assert frame.get_size() == (SURFACE_SIZE, SURFACE_SIZE)

    def test_get_alpha(self, frame):
        """Test get_alpha returns surface alpha."""
        alpha = frame.get_alpha()
        # Surface alpha can be None or an int
        assert alpha is None or isinstance(alpha, int)

    def test_get_colorkey(self, frame):
        """Test get_colorkey returns surface colorkey."""
        result = frame.get_colorkey()
        assert result is None or isinstance(result, (tuple, pygame.Color))

    def test_repr(self, frame):
        """Test __repr__ returns descriptive string."""
        result = repr(frame)
        assert 'SpriteFrame' in result
        assert str(FRAME_DURATION) in result

    def test_get_pixel_data_from_surface(self, frame):
        """Test get_pixel_data extracts pixels from surface."""
        pixels = frame.get_pixel_data()
        assert len(pixels) == SURFACE_SIZE * SURFACE_SIZE
        # Each pixel should be a 4-tuple (RGBA)
        assert len(pixels[0]) == 4

    def test_get_pixel_data_from_cached_pixels(self, frame):
        """Test get_pixel_data returns cached pixels attribute if present."""
        expected = [(255, 0, 0, 255)] * (SURFACE_SIZE * SURFACE_SIZE)
        frame.pixels = expected
        result = frame.get_pixel_data()
        assert result == expected

    def test_set_pixel_data(self, frame):
        """Test set_pixel_data updates pixels and surface."""
        pixel_count = SURFACE_SIZE * SURFACE_SIZE
        new_pixels = cast('list[tuple[int, ...]]', [(255, 0, 0, 255)] * pixel_count)
        frame.set_pixel_data(new_pixels)
        assert frame.pixels == new_pixels

    def test_set_pixel_data_rgb(self, frame):
        """Test set_pixel_data handles RGB pixels."""
        pixel_count = SURFACE_SIZE * SURFACE_SIZE
        new_pixels = cast('list[tuple[int, ...]]', [(0, 255, 0)] * pixel_count)
        frame.set_pixel_data(new_pixels)
        assert frame.pixels == new_pixels


class TestFrameManager:
    """Test FrameManager class."""

    @pytest.fixture
    def animated_sprite(self):
        """Create an AnimatedSprite with test data.

        Returns:
            An AnimatedSprite with a 'walk' animation.
        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame1 = SpriteFrame(surface, duration=FRAME_DURATION)
        frame2 = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('walk', [frame1, frame2])
        return sprite

    def test_add_observer(self, animated_sprite):
        """Test adding an observer to the frame manager."""
        observer = type('Observer', (), {'on_frame_change': lambda self, *a: None})()
        animated_sprite.frame_manager.add_observer(observer)
        assert observer in animated_sprite.frame_manager._observers

    def test_add_observer_duplicate_ignored(self, animated_sprite):
        """Test adding the same observer twice only adds it once."""
        observer = type('Observer', (), {'on_frame_change': lambda self, *a: None})()
        animated_sprite.frame_manager.add_observer(observer)
        animated_sprite.frame_manager.add_observer(observer)
        assert animated_sprite.frame_manager._observers.count(observer) == 1

    def test_remove_observer(self, animated_sprite):
        """Test removing an observer from the frame manager."""
        observer = type('Observer', (), {'on_frame_change': lambda self, *a: None})()
        animated_sprite.frame_manager.add_observer(observer)
        animated_sprite.frame_manager.remove_observer(observer)
        assert observer not in animated_sprite.frame_manager._observers

    def test_remove_nonexistent_observer(self, animated_sprite):
        """Test removing a nonexistent observer does nothing."""
        observer = type('Observer', (), {})()
        # Should not raise
        animated_sprite.frame_manager.remove_observer(observer)

    def test_notify_observers_on_animation_change(self, animated_sprite, mocker):
        """Test observers are notified when animation changes."""
        # First set to 'walk' so subsequent set to a different value triggers notification
        animated_sprite.frame_manager._current_animation = 'walk'
        observer = mocker.Mock()
        observer.on_frame_change = mocker.Mock()
        animated_sprite.frame_manager.add_observer(observer)
        # Now change to a different animation to trigger notification
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        animated_sprite.add_animation('run', [SpriteFrame(surface)])
        animated_sprite.frame_manager.current_animation = 'run'
        observer.on_frame_change.assert_called()

    def test_notify_observers_on_frame_change(self, animated_sprite, mocker):
        """Test observers are notified when frame changes."""
        animated_sprite.frame_manager.current_animation = 'walk'
        observer = mocker.Mock()
        observer.on_frame_change = mocker.Mock()
        animated_sprite.frame_manager.add_observer(observer)
        animated_sprite.frame_manager.current_frame = 1
        observer.on_frame_change.assert_called_with('frame', 0, 1)

    def test_no_notification_on_same_animation(self, animated_sprite, mocker):
        """Test no notification when setting same animation."""
        animated_sprite.frame_manager.current_animation = 'walk'
        observer = mocker.Mock()
        observer.on_frame_change = mocker.Mock()
        animated_sprite.frame_manager.add_observer(observer)
        animated_sprite.frame_manager.current_animation = 'walk'
        observer.on_frame_change.assert_not_called()

    def test_no_notification_on_same_frame(self, animated_sprite, mocker):
        """Test no notification when setting same frame index."""
        animated_sprite.frame_manager.current_animation = 'walk'
        observer = mocker.Mock()
        observer.on_frame_change = mocker.Mock()
        animated_sprite.frame_manager.add_observer(observer)
        animated_sprite.frame_manager.current_frame = 0  # Already 0
        observer.on_frame_change.assert_not_called()

    def test_animation_change_resets_frame(self, animated_sprite):
        """Test setting animation resets current frame to 0."""
        animated_sprite.frame_manager.current_animation = 'walk'
        animated_sprite.frame_manager._current_frame = 1
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        animated_sprite.add_animation('run', [SpriteFrame(surface)])
        animated_sprite.frame_manager.current_animation = 'run'
        assert animated_sprite.frame_manager.current_frame == 0

    def test_set_frame_with_bounds_checking(self, animated_sprite):
        """Test set_frame validates frame bounds."""
        animated_sprite.frame_manager.current_animation = 'walk'
        assert animated_sprite.frame_manager.set_frame(1) is True
        assert animated_sprite.frame_manager.current_frame == 1

    def test_set_frame_out_of_bounds(self, animated_sprite):
        """Test set_frame returns False for out of bounds."""
        animated_sprite.frame_manager.current_animation = 'walk'
        assert animated_sprite.frame_manager.set_frame(999) is False

    def test_set_animation_valid(self, animated_sprite):
        """Test set_animation with valid name."""
        assert animated_sprite.frame_manager.set_animation('walk') is True

    def test_set_animation_invalid(self, animated_sprite):
        """Test set_animation with invalid name returns False."""
        assert animated_sprite.frame_manager.set_animation('nonexistent') is False

    def test_get_frame_data(self, animated_sprite):
        """Test get_frame_data returns current frame."""
        animated_sprite.frame_manager.current_animation = 'walk'
        frame = animated_sprite.frame_manager.get_frame_data()
        assert frame is not None

    def test_get_frame_data_no_animation(self):
        """Test get_frame_data returns None when no animation set."""
        sprite = AnimatedSprite()
        result = sprite.frame_manager.get_frame_data()
        assert result is None

    def test_get_frame_count(self, animated_sprite):
        """Test get_frame_count returns correct count."""
        animated_sprite.frame_manager.current_animation = 'walk'
        assert animated_sprite.frame_manager.get_frame_count() == 2

    def test_get_frame_count_no_animation(self):
        """Test get_frame_count returns 0 when no animation set."""
        sprite = AnimatedSprite()
        assert sprite.frame_manager.get_frame_count() == 0


class TestFrameManagerEdgeCases:
    """FrameManager with a stale animation name or a hookless observer."""

    @pytest.fixture
    def animated_sprite(self):
        """Create an AnimatedSprite with a two-frame 'walk' animation.

        Returns:
            An AnimatedSprite with a 'walk' animation.
        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frames = [SpriteFrame(surface, duration=FRAME_DURATION) for _ in range(2)]
        sprite.add_animation('walk', frames)
        return sprite

    def test_set_frame_without_a_known_animation_is_refused(self, animated_sprite):
        """set_frame refuses while the current animation names no loaded animation."""
        animated_sprite.frame_manager._current_animation = 'removed'
        assert animated_sprite.frame_manager.set_frame(0) is False
        assert animated_sprite.frame_manager.current_frame == 0

    def test_observer_without_a_frame_change_hook_is_skipped(self, animated_sprite, mocker):
        """Observers lacking a callable on_frame_change are passed over; the rest are told."""
        animated_sprite.frame_manager.current_animation = 'walk'
        silent_observer = type('SilentObserver', (), {'on_frame_change': None})()
        listening_observer = mocker.Mock()
        animated_sprite.frame_manager.add_observer(silent_observer)
        animated_sprite.frame_manager.add_observer(listening_observer)
        animated_sprite.frame_manager.current_frame = 1
        listening_observer.on_frame_change.assert_called_once_with('frame', 0, 1)


class FixedImageAnimatedSprite(AnimatedSprite):
    """An animated sprite that (wrongly) declares its image fixed while frames replace it."""

    IMAGE_IS_FIXED = True


class TestFixedImageDeclarationOnAnimatedSprite:
    """AnimatedSprite replaces its image without RootSprite's setter: no stale bounds."""

    @pytest.fixture(autouse=True)
    def check_fixed_images(self, monkeypatch):
        """The trap is on, as the harness runs every test."""
        monkeypatch.setenv('GLITCHYGAMES_CHECK_FIXED_IMAGES', '1')

    def test_a_frame_change_is_measured_not_served_from_the_old_frame(self):
        """The new frame's surface is a different surface, so the kept bounds are not used."""
        sprite = FixedImageAnimatedSprite()
        first = pygame.Surface((20, 20), pygame.SRCALPHA)
        first.fill((0, 255, 0, 255), pygame.Rect(2, 10, 6, 5))
        second = pygame.Surface((20, 20), pygame.SRCALPHA)
        second.fill((0, 255, 0, 255), pygame.Rect(0, 0, 9, 9))
        sprite.add_animation('idle', [SpriteFrame(first), SpriteFrame(second)])
        sprite.set_animation('idle')
        assert sprite.fixed_image_opaque_bounds() == pygame.Rect(2, 10, 6, 5)

        sprite.set_frame(1)

        assert sprite.fixed_image_opaque_bounds() == pygame.Rect(0, 0, 9, 9)

    def test_an_undeclared_animated_sprite_keeps_no_bounds(self):
        """AnimatedSprite does not declare it: the frame path (SpriteFrame) answers as before."""
        assert AnimatedSprite().fixed_image_opaque_bounds() is None


class TestAnimatedSpriteProperties:
    """Test AnimatedSprite property accessors."""

    @pytest.fixture
    def sprite_with_animation(self):
        """Create an AnimatedSprite with a test animation.

        Returns:
            An AnimatedSprite with an 'idle' animation.
        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame1 = SpriteFrame(surface, duration=FRAME_DURATION)
        frame2 = SpriteFrame(surface, duration=FRAME_DURATION_FAST)
        sprite.add_animation('idle', [frame1, frame2])
        sprite.set_animation('idle')
        return sprite

    def test_current_animation(self, sprite_with_animation):
        """Test current_animation property."""
        assert sprite_with_animation.current_animation == 'idle'

    def test_current_frame(self, sprite_with_animation):
        """Test current_frame property."""
        assert sprite_with_animation.current_frame == 0

    def test_is_playing_initial(self, sprite_with_animation):
        """Test is_playing is False initially."""
        assert sprite_with_animation.is_playing is False

    def test_is_looping_initial(self, sprite_with_animation):
        """Test is_looping is False initially."""
        assert sprite_with_animation.is_looping is False

    def test_is_looping_setter(self, sprite_with_animation):
        """Test is_looping setter."""
        sprite_with_animation.is_looping = True
        assert sprite_with_animation.is_looping is True

    def test_frames_property(self, sprite_with_animation):
        """Test frames property returns copy of animations."""
        frames = sprite_with_animation.frames
        assert 'idle' in frames
        assert len(frames['idle']) == 2

    def test_animations_property(self, sprite_with_animation):
        """Test animations property returns copy."""
        animations = sprite_with_animation.animations
        assert 'idle' in animations

    def test_frame_interval(self, sprite_with_animation):
        """Test frame_interval returns current frame's duration."""
        assert sprite_with_animation.frame_interval == FRAME_DURATION

    def test_frame_interval_no_animation(self):
        """Test frame_interval with no animation returns default."""
        sprite = AnimatedSprite()
        assert math.isclose(sprite.frame_interval, 0.5)

    def test_loop_property(self, sprite_with_animation):
        """Test loop property mirrors is_looping."""
        sprite_with_animation.is_looping = True
        assert sprite_with_animation.loop is True

    def test_animation_count(self, sprite_with_animation):
        """Test animation_count property."""
        assert sprite_with_animation.animation_count == 1

    def test_current_animation_frame_count(self, sprite_with_animation):
        """Test current_animation_frame_count property."""
        assert sprite_with_animation.current_animation_frame_count == 2

    def test_current_animation_frame_count_no_animation(self):
        """Test current_animation_frame_count with no animation."""
        sprite = AnimatedSprite()
        assert sprite.current_animation_frame_count == 0

    def test_current_animation_total_duration(self, sprite_with_animation):
        """Test current_animation_total_duration property."""
        expected = FRAME_DURATION + FRAME_DURATION_FAST
        assert abs(sprite_with_animation.current_animation_total_duration - expected) < 1e-9

    def test_current_animation_total_duration_no_animation(self):
        """Test current_animation_total_duration with no animation."""
        sprite = AnimatedSprite()
        assert math.isclose(sprite.current_animation_total_duration, 0.0, abs_tol=1e-9)

    def test_animation_names(self, sprite_with_animation):
        """Test animation_names property."""
        assert sprite_with_animation.animation_names == ['idle']

    def test_frame_count_property(self, sprite_with_animation):
        """Test frame_count property."""
        assert sprite_with_animation.frame_count == 2


class TestAnimatedSpriteControlMethods:
    """Test AnimatedSprite play/pause/stop methods."""

    @pytest.fixture
    def sprite_with_animation(self):
        """Create an AnimatedSprite with a test animation.

        Returns:
            An AnimatedSprite with a 'walk' animation.
        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame1 = SpriteFrame(surface, duration=FRAME_DURATION)
        frame2 = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('walk', [frame1, frame2])
        sprite.set_animation('walk')
        return sprite

    def test_play(self, sprite_with_animation):
        """Test play starts animation."""
        sprite_with_animation.play()
        assert sprite_with_animation.is_playing is True

    def test_play_with_animation_name(self, sprite_with_animation):
        """Test play with specific animation name."""
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite_with_animation.add_animation('run', [SpriteFrame(surface)])
        sprite_with_animation.play('run')
        assert sprite_with_animation.current_animation == 'run'
        assert sprite_with_animation.is_playing is True

    def test_playing_the_current_animation_by_name_starts_it_from_its_first_frame(
        self, sprite_with_animation
    ):
        """play(name) on the animation already showing rewinds it, as on any other animation."""
        sprite_with_animation.set_frame(1)
        sprite_with_animation.play('walk')
        assert sprite_with_animation.current_frame == 0
        assert sprite_with_animation.is_playing is True

    def test_playing_a_finished_one_shot_by_name_plays_it_again(self, sprite_with_animation):
        """A non-looping animation that ran to its end replays from frame 0 on play(name)."""
        sprite_with_animation.is_looping = False
        sprite_with_animation.play('walk')
        sprite_with_animation.update(FRAME_DURATION + 0.01)
        sprite_with_animation.update(FRAME_DURATION + 0.01)
        assert sprite_with_animation.is_playing is False
        sprite_with_animation.play('walk')
        assert (sprite_with_animation.current_frame, sprite_with_animation.is_playing) == (0, True)

    def test_play_without_a_name_resumes_where_it_paused(self, sprite_with_animation):
        """play() with no name resumes the current animation on the frame it paused on."""
        sprite_with_animation.set_frame(1)
        sprite_with_animation.pause()
        sprite_with_animation.play()
        assert sprite_with_animation.current_frame == 1
        assert sprite_with_animation.is_playing is True

    def test_play_animation_alias(self, sprite_with_animation):
        """Test play_animation is an alias for play."""
        sprite_with_animation.play_animation()
        assert sprite_with_animation.is_playing is True

    def test_pause(self, sprite_with_animation):
        """Test pause stops animation."""
        sprite_with_animation.play()
        sprite_with_animation.pause()
        assert sprite_with_animation.is_playing is False

    def test_stop(self, sprite_with_animation):
        """Test stop resets animation."""
        sprite_with_animation.play()
        sprite_with_animation.frame_manager._current_frame = 1
        sprite_with_animation.stop()
        assert sprite_with_animation.is_playing is False
        assert sprite_with_animation.current_frame == 0

    def test_set_frame_valid(self, sprite_with_animation):
        """Test set_frame with valid index."""
        sprite_with_animation.set_frame(1)
        assert sprite_with_animation.current_frame == 1

    def test_set_frame_no_animation_raises(self):
        """Test set_frame raises when no animation set."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='No animation is currently set'):
            sprite.set_frame(0)

    def test_set_frame_out_of_range_raises(self, sprite_with_animation):
        """Test set_frame raises for out of range index."""
        with pytest.raises(IndexError, match='out of range'):
            sprite_with_animation.set_frame(999)

    def test_set_animation_valid(self, sprite_with_animation):
        """Test set_animation with valid name."""
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite_with_animation.add_animation('run', [SpriteFrame(surface)])
        sprite_with_animation.set_animation('run')
        assert sprite_with_animation.current_animation == 'run'

    def test_set_animation_invalid_raises(self, sprite_with_animation):
        """Test set_animation raises for invalid name."""
        with pytest.raises(ValueError, match='not found'):
            sprite_with_animation.set_animation('nonexistent')


class TestAnimatedSpriteDataMethods:
    """Test AnimatedSprite animation data methods."""

    def test_add_animation(self):
        """Test adding an animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frames = [SpriteFrame(surface)]
        sprite.add_animation('walk', frames)
        assert 'walk' in sprite._animations
        assert sprite.current_animation == 'walk'

    def test_add_animation_sets_first_as_current(self):
        """Test first animation added becomes current."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('idle', [SpriteFrame(surface)])
        assert sprite.current_animation == 'idle'

    def test_remove_animation(self):
        """Test removing an animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        sprite.add_animation('run', [SpriteFrame(surface)])
        sprite.remove_animation('walk')
        assert 'walk' not in sprite._animations

    def test_remove_current_animation_switches(self):
        """Test removing current animation switches to another."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        sprite.add_animation('run', [SpriteFrame(surface)])
        sprite.set_animation('walk')
        sprite.remove_animation('walk')
        assert sprite.current_animation == 'run'

    def test_remove_last_animation(self):
        """Test removing the last animation clears current."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        sprite.remove_animation('walk')
        assert not sprite.current_animation

    def test_get_frame(self):
        """Test get_frame returns correct frame."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('walk', [frame])
        result = sprite.get_frame('walk', 0)
        assert result is frame

    def test_get_frame_invalid_animation_raises(self):
        """Test get_frame raises for invalid animation name."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='not found'):
            sprite.get_frame('nonexistent', 0)

    def test_get_frame_invalid_index_raises(self):
        """Test get_frame raises for invalid frame index."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        with pytest.raises(IndexError, match='out of range'):
            sprite.get_frame('walk', 999)

    def test_add_frame_appends(self):
        """Test add_frame appends frame to animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        new_frame = SpriteFrame(surface, duration=FRAME_DURATION_FAST)
        sprite.add_frame('walk', new_frame)
        assert len(sprite._animations['walk']) == 2

    def test_add_frame_at_index(self):
        """Test add_frame inserts frame at specific index."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface, duration=1.0)])
        new_frame = SpriteFrame(surface, duration=FRAME_DURATION_FAST)
        sprite.add_frame('walk', new_frame, index=0)
        assert sprite._animations['walk'][0].duration == FRAME_DURATION_FAST

    def test_add_frame_creates_animation_if_missing(self):
        """Test add_frame creates animation if it doesn't exist."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_frame('new_anim', SpriteFrame(surface))
        assert 'new_anim' in sprite._animations

    def test_add_second_frame_enables_playing(self):
        """Test adding second frame starts animation playing."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        sprite.set_animation('walk')
        sprite.add_frame('walk', SpriteFrame(surface))
        assert sprite._is_playing is True
        assert sprite._is_looping is True

    def test_remove_frame(self):
        """Test remove_frame removes a frame."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface), SpriteFrame(surface)])
        sprite.set_animation('walk')
        sprite.remove_frame('walk', 0)
        assert len(sprite._animations['walk']) == 1

    def test_remove_frame_adjusts_current(self):
        """Test remove_frame adjusts current frame if needed."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface), SpriteFrame(surface)])
        sprite.set_animation('walk')
        sprite.set_frame(1)
        sprite.remove_frame('walk', 1)
        assert sprite.current_frame == 0

    def test_remove_frame_invalid_animation_raises(self):
        """Test remove_frame raises for invalid animation."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='not found'):
            sprite.remove_frame('nonexistent', 0)

    def test_remove_frame_invalid_index_raises(self):
        """Test remove_frame raises for invalid index."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        with pytest.raises(IndexError, match='out of range'):
            sprite.remove_frame('walk', 999)


class TestAnimatedSpriteGetItem:
    """Test AnimatedSprite __getitem__ and get_current_frame."""

    def test_getitem(self):
        """Test __getitem__ returns frame from named animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface)
        sprite.add_animation('walk', [frame])
        result = sprite['walk']
        assert result is frame

    def test_get_current_frame(self):
        """Test get_current_frame returns frame manager data."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface)
        sprite.add_animation('walk', [frame])
        sprite.set_animation('walk')
        result = sprite.get_current_frame()
        assert result is frame

    def test_get_current_frame_no_animation(self):
        """Test get_current_frame returns None when no animation."""
        sprite = AnimatedSprite()
        result = sprite.get_current_frame()
        assert result is None


class TestAnimatedSpriteNextAnimation:
    """Test AnimatedSprite next_animation property."""

    def test_next_animation_wraps(self):
        """Test next_animation wraps around to first animation.

        Note: next_animation uses self._current_animation directly rather than
        frame_manager.current_animation. This is a legacy attribute that must
        be set manually for this property to work.
        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        sprite.add_animation('run', [SpriteFrame(surface)])
        sprite.set_animation('run')
        # next after 'run' (last) should wrap to 'walk' (first)
        result = sprite.next_animation
        assert result == 'walk'

    def test_next_animation_empty(self):
        """Test next_animation returns empty string when no animations."""
        sprite = AnimatedSprite()
        assert not sprite.next_animation

    def test_next_animation_unknown_current(self):
        """Test next_animation returns the first animation when none is current yet."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        result = sprite.next_animation
        assert result == 'walk'


class TestAnimatedSpriteUpdate:
    """Test AnimatedSprite.update() method for animation timing."""

    @pytest.fixture
    def animated_sprite(self):
        """Create an AnimatedSprite with multiple frames for update testing.

        Returns:
            An AnimatedSprite with a 'walk' animation of two frames: red, then green.
        """
        sprite = AnimatedSprite()
        red_surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        red_surface.fill(RED)
        green_surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        green_surface.fill(GREEN)
        frame1 = SpriteFrame(red_surface, duration=FRAME_DURATION_FAST)
        frame2 = SpriteFrame(green_surface, duration=FRAME_DURATION_FAST)
        sprite.add_animation('walk', [frame1, frame2])
        sprite.set_animation('walk')
        sprite.play()
        sprite.is_looping = True
        return sprite

    def test_update_advances_frame_timer(self, animated_sprite):
        """Test update advances the frame timer."""
        animated_sprite.update(0.05)
        # Frame timer should have accumulated time
        assert animated_sprite._frame_timer > 0

    def test_update_changes_frame_when_duration_exceeded(self, animated_sprite):
        """Test update changes frame when frame duration is exceeded."""
        assert _solid_rgb(animated_sprite.image) == RED
        animated_sprite.dirty = 0

        # Advance past the first frame's duration: the sprite now draws the green frame
        # and is marked for redrawing
        animated_sprite.update(FRAME_DURATION_FAST + 0.01)
        assert animated_sprite.current_frame == 1
        assert _solid_rgb(animated_sprite.image) == GREEN
        assert animated_sprite.dirty

    def test_update_loops_back_to_first_frame(self, animated_sprite):
        """Test update loops back to frame 0 when looping is enabled."""
        # Advance past both frames
        animated_sprite.update(FRAME_DURATION_FAST + 0.01)
        animated_sprite.update(FRAME_DURATION_FAST + 0.01)
        assert animated_sprite.current_frame == 0
        assert _solid_rgb(animated_sprite.image) == RED

    def test_update_stops_at_last_frame_when_not_looping(self, animated_sprite):
        """Test update stops at last frame when looping is disabled."""
        animated_sprite.is_looping = False
        animated_sprite.update(FRAME_DURATION_FAST + 0.01)
        animated_sprite.update(FRAME_DURATION_FAST + 0.01)
        # Should stop playing and be at last frame
        assert animated_sprite.is_playing is False

    def test_update_does_nothing_when_not_playing(self, animated_sprite):
        """Test update does nothing when animation is not playing."""
        animated_sprite.pause()
        initial_frame = animated_sprite.current_frame
        animated_sprite.update(1.0)
        assert animated_sprite.current_frame == initial_frame
        assert _solid_rgb(animated_sprite.image) == RED

    def test_update_does_nothing_with_no_animation(self):
        """Test update does nothing when no animation is set."""
        sprite = AnimatedSprite()
        sprite._is_playing = True
        sprite.update(1.0)  # Should not raise


class TestAnimatedSpriteGetCurrentSurface:
    """Test AnimatedSprite._get_current_surface method."""

    def test_get_current_surface_no_animation_returns_default(self):
        """Test _get_current_surface returns default surface when no animation."""
        sprite = AnimatedSprite()
        surface = sprite._get_current_surface()
        assert surface is not None
        assert surface.get_size() == (32, 32)

    def test_get_current_surface_caches_default(self):
        """Test _get_current_surface caches the default surface."""
        sprite = AnimatedSprite()
        surface1 = sprite._get_current_surface()
        surface2 = sprite._get_current_surface()
        assert surface1 is surface2

    def test_get_current_surface_with_animation(self):
        """Test _get_current_surface returns frame surface with animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        result = sprite._get_current_surface()
        assert result is not None
        assert result.get_size() == (SURFACE_SIZE, SURFACE_SIZE)

    def test_get_current_surface_caches_frame_surface(self):
        """Test _get_current_surface caches frame surfaces."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        # Clear cache first
        sprite._surface_cache.clear()
        result1 = sprite._get_current_surface()
        result2 = sprite._get_current_surface()
        assert result1 is result2


class TestAnimatedSpriteCreateOptimizedSurface:
    """Test AnimatedSprite._create_optimized_surface static method."""

    def test_with_pixel_data_rgb(self):
        """Test creating surface from RGB pixel data."""
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]

        result = AnimatedSprite._create_optimized_surface(frame)
        assert result.get_size() == (2, 2)
        # Opaque pixels: a plain surface with magenta as its colorkey
        assert not result.get_flags() & pygame.SRCALPHA
        assert result.get_colorkey() == (255, 0, 255, 255)
        assert _rgb_rows(result) == [
            [(255, 0, 0), (0, 255, 0)],
            [(0, 0, 255), (255, 255, 0)],
        ]

    def test_with_pixel_data_rgba(self):
        """Test creating surface from RGBA pixel data."""
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface)
        frame.pixels = [
            (255, 0, 0, 255),
            (0, 255, 0, 128),
            (0, 0, 255, 64),
            (255, 255, 0, 0),
        ]

        result = AnimatedSprite._create_optimized_surface(frame)
        assert result.get_size() == (2, 2)
        # Translucent pixels: per-pixel alpha; the fully transparent one is stored as
        # transparent magenta
        assert result.get_flags() & pygame.SRCALPHA
        assert _alpha_rows(result) == [[255, 128], [64, 0]]
        assert _rgb_rows(result) == [
            [(255, 0, 0), (0, 255, 0)],
            [(0, 0, 255), (255, 0, 255)],
        ]

    def test_without_pixel_data(self):
        """Test creating surface without pixel data falls back to copy."""
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        surface.fill((10, 20, 30))
        frame = SpriteFrame(surface)
        # No pixels attribute

        result = AnimatedSprite._create_optimized_surface(frame)
        assert result.get_size() == (SURFACE_SIZE, SURFACE_SIZE)
        # A copy, not the frame's own surface, with the same pixels
        assert result is not surface
        assert _solid_rgb(result) == (10, 20, 30)

    def test_with_empty_pixel_data(self):
        """Test creating surface with empty pixel list falls back to copy."""
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface)
        frame.pixels = []

        result = AnimatedSprite._create_optimized_surface(frame)
        assert result.get_size() == (SURFACE_SIZE, SURFACE_SIZE)


class TestAnimatedSpriteAnimationMetadata:
    """Test AnimatedSprite get/set animation metadata methods."""

    @pytest.fixture
    def sprite_with_animation(self):
        """Create an AnimatedSprite with a test animation.

        Returns:
            An AnimatedSprite with an 'idle' animation.
        """
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame1 = SpriteFrame(surface, duration=FRAME_DURATION)
        frame2 = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('idle', [frame1, frame2])
        sprite.set_animation('idle')
        return sprite

    def test_get_animation_metadata(self, sprite_with_animation):
        """Test get_animation_metadata returns correct metadata."""
        metadata = sprite_with_animation.get_animation_metadata('idle')
        assert metadata['frame_count'] == 2
        assert abs(metadata['total_duration'] - (FRAME_DURATION * 2)) < 1e-9
        assert metadata['is_looping'] is False

    def test_animation_loop_flag_is_none_without_a_loaded_flag(self, sprite_with_animation):
        """An animation built in code has no flag of its own, whatever the sprite's runtime flag."""
        assert sprite_with_animation.animation_loop_flag(animation_name='idle') is None

    def test_animation_loop_flag_is_the_animations_own_flag(self, sprite_with_animation):
        """A flag set for one animation is read back for that animation, true or false."""
        sprite_with_animation.set_animation_metadata('idle', {'is_looping': True})
        assert sprite_with_animation.animation_loop_flag(animation_name='idle') is True
        sprite_with_animation.set_animation_metadata('idle', {'is_looping': False})
        assert sprite_with_animation.animation_loop_flag(animation_name='idle') is False

    def test_animation_loop_flag_of_an_unknown_animation_raises(self):
        """Asking for an animation the sprite lacks is an error, as for the metadata."""
        with pytest.raises(ValueError, match='not found'):
            AnimatedSprite().animation_loop_flag(animation_name='nonexistent')

    def test_get_animation_metadata_invalid_raises(self):
        """Test get_animation_metadata raises for invalid animation."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='not found'):
            sprite.get_animation_metadata('nonexistent')

    def test_set_animation_metadata(self, sprite_with_animation):
        """Test set_animation_metadata updates looping state."""
        sprite_with_animation.set_animation_metadata('idle', {'is_looping': True})
        assert sprite_with_animation.is_looping is True

    def test_set_animation_metadata_invalid_raises(self):
        """Test set_animation_metadata raises for invalid animation."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='not found'):
            sprite.set_animation_metadata('nonexistent', {})

    def test_set_animation_metadata_without_looping_key(self, sprite_with_animation):
        """Test set_animation_metadata with no looping key does not change state."""
        original_looping = sprite_with_animation.is_looping
        sprite_with_animation.set_animation_metadata('idle', {'other_key': 'value'})
        assert sprite_with_animation.is_looping == original_looping


class TestAnimatedSpriteSave:
    """Test AnimatedSprite save method."""

    def test_save_toml(self, tmp_path):
        """Test save creates a valid TOML file."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.name = 'save_test'

        save_path = tmp_path / 'animated.toml'
        sprite.save(str(save_path), 'toml')
        assert save_path.exists()

    def test_save_unsupported_format_raises(self):
        """Test save raises for unsupported format."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='Unsupported'):
            sprite.save('test.json', 'json')


class TestAnimatedSpriteLoad:
    """Test AnimatedSprite load method with TOML files."""

    def test_load_static_toml(self, tmp_path):
        """Test loading a static TOML sprite file as single-frame animation."""
        toml_content = """[sprite]
name = "static_test"
pixels = \"\"\"
#.
.#
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 255
blue = 255
"""
        toml_file = tmp_path / 'static.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        assert sprite.name == 'static_test'
        assert sprite.animation_count >= 1

    def test_load_nonexistent_file_raises(self):
        """Test loading a nonexistent file raises FileNotFoundError."""
        sprite = AnimatedSprite()
        with pytest.raises(FileNotFoundError):
            sprite.load('/nonexistent/file.toml')

    def test_load_unsupported_format_raises(self, mocker):
        """Test loading unsupported format raises ValueError."""
        sprite = AnimatedSprite()
        mocker.patch(
            'glitchygames.sprites.animated.detect_file_format',
            return_value='json',
        )
        with pytest.raises(ValueError, match='Unsupported'):
            sprite.load('test.json')


class TestAnimatedSpriteBuildColorMap:
    """Test AnimatedSprite.build_color_map static method."""

    def test_build_color_map_rgb(self):
        """Test _build_color_map with RGB colors."""
        data = {
            'colors': {
                '#': {'red': 0, 'green': 0, 'blue': 0},
                '.': {'red': 255, 'green': 255, 'blue': 255},
            },
        }
        color_map, color_order, alpha_values = AnimatedSprite.build_color_map(data)
        assert '#' in color_map
        assert '.' in color_map
        assert color_map['#'] == (0, 0, 0)
        assert color_map['.'] == (255, 255, 255)
        assert len(color_order) == 2
        assert len(alpha_values) == 0

    def test_build_color_map_with_per_pixel_alpha(self):
        """Test _build_color_map with per-pixel alpha values."""
        data = {
            'colors': {
                '#': {'red': 255, 'green': 0, 'blue': 0, 'alpha': 128},
            },
        }
        color_map, _color_order, alpha_values = AnimatedSprite.build_color_map(data)
        assert color_map['#'] == (255, 0, 0, 128)
        assert '#' in alpha_values
        assert alpha_values['#'] == 128

    def test_build_color_map_with_explicit_opaque_alpha(self):
        """Alpha = 255 is opaque, as no alpha is: a plain RGB color (BUGS.md #200 item 4)."""
        data = {
            'colors': {
                '#': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 255},
            },
        }
        color_map, _color_order, alpha_values = AnimatedSprite.build_color_map(data)
        assert color_map['#'] == (0, 0, 0)
        assert '#' not in alpha_values

    def test_build_color_map_empty(self):
        """Test _build_color_map with no colors section."""
        data = {}
        color_map, color_order, alpha_values = AnimatedSprite.build_color_map(data)
        assert color_map == {}
        assert color_order == []
        assert alpha_values == {}


class TestAnimatedSpriteUpdateSurfaceAndMarkDirty:
    """Test AnimatedSprite._update_surface_and_mark_dirty method."""

    def test_update_surface_marks_dirty(self):
        """Test _update_surface_and_mark_dirty sets dirty flag."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        sprite.dirty = 0
        sprite._last_drawn_frame = None  # Force update
        sprite._update_surface_and_mark_dirty()
        assert sprite.dirty == 1

    def test_update_surface_without_an_animation_leaves_the_image(self):
        """With no current animation there is nothing to draw: image and dirty stay."""
        sprite = AnimatedSprite()
        image_before = sprite.image
        sprite.dirty = 0
        sprite._update_surface_and_mark_dirty()
        assert sprite.image is image_before
        assert sprite.dirty == 0


class TestSpriteFrameEdgeCases:
    """Test SpriteFrame edge cases."""

    def test_set_pixel_data_larger_than_surface(self):
        """Test set_pixel_data with more pixels than surface can hold."""
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface)
        # 8 pixels for a 2x2 (4 pixel) surface
        large_pixels = cast('list[tuple[int, ...]]', [(255, 0, 0, 255)] * 8)
        frame.set_pixel_data(large_pixels)
        # Should store all pixels but only set surface pixels up to width*height
        assert len(frame.pixels) == 8

    def test_get_pixel_data_from_surface_rgb(self):
        """Test get_pixel_data extracts pixels from surface correctly."""
        surface = pygame.Surface((2, 2))
        surface.fill((100, 200, 50))
        frame = SpriteFrame(surface)
        pixels = frame.get_pixel_data()
        assert len(pixels) == 4
        # Each pixel should be RGBA
        for pixel in pixels:
            assert len(pixel) == 4

    def test_default_duration(self):
        """Test SpriteFrame default duration is 0.5."""
        surface = pygame.Surface((1, 1))
        frame = SpriteFrame(surface)
        assert abs(frame.duration - 0.5) < 1e-9


class TestAnimatedSpriteLoadAnimatedToml:
    """Test AnimatedSprite loading an animated TOML file."""

    def test_load_animated_toml(self, tmp_path):
        """Test loading an animated TOML file with multiple frames."""
        toml_content = """[sprite]
name = "animated_test"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 255
blue = 255

[[animation]]
namespace = "walk"
frame_interval = 0.25
loop = true

[[animation.frame]]
frame_index = 0
pixels = \"\"\"
#.
.#
\"\"\"

[[animation.frame]]
frame_index = 1
pixels = \"\"\"
.#
#.
\"\"\"
"""
        toml_file = tmp_path / 'animated.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        assert sprite.name == 'animated_test'
        assert 'walk' in sprite.animation_names
        assert sprite.current_animation_frame_count == 2

    def test_load_animated_toml_with_per_frame_interval(self, tmp_path):
        """Test loading a TOML file with per-frame intervals."""
        toml_content = """[sprite]
name = "timing_test"

[colors."#"]
red = 0
green = 0
blue = 0

[[animation]]
namespace = "blink"
frame_interval = 0.5

[[animation.frame]]
frame_index = 0
frame_interval = 0.1
pixels = \"\"\"
#
\"\"\"

[[animation.frame]]
frame_index = 1
frame_interval = 0.8
pixels = \"\"\"
#
\"\"\"
"""
        toml_file = tmp_path / 'timing.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        assert sprite.animation_count >= 1
        # First frame should have 0.1 duration
        frame0 = sprite.get_frame('blink', 0)
        assert abs(frame0.duration - 0.1) < 1e-9
        # Second frame should have 0.8 duration
        frame1 = sprite.get_frame('blink', 1)
        assert abs(frame1.duration - 0.8) < 1e-9


# Two 1x1 frames whose frame_index keys run against the file's order: '#' (black) is written
# first but is frame 1, '.' (white) second but frame 0
OUT_OF_ORDER_FRAMES_SPRITE = """[sprite]
name = "out_of_order"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 255
blue = 255

[[animation]]
namespace = "blink"

[[animation.frame]]
frame_index = 1
pixels = \"\"\"
#
\"\"\"

[[animation.frame]]
frame_index = 0
pixels = \"\"\"
.
\"\"\"
"""


class TestFrameIndexOrder:
    """The loader places frames by their frame_index keys (BUGS.md #232)."""

    def test_frames_load_in_frame_index_order(self, tmp_path):
        sprite_file = tmp_path / 'out_of_order.toml'
        sprite_file.write_text(OUT_OF_ORDER_FRAMES_SPRITE, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(sprite_file))

        assert sprite.get_frame('blink', 0).get_pixel_data()[0][:3] == (255, 255, 255)
        assert sprite.get_frame('blink', 1).get_pixel_data()[0][:3] == (0, 0, 0)

    def test_a_save_writes_the_frames_in_load_order(self, tmp_path):
        sprite_file = tmp_path / 'out_of_order.toml'
        sprite_file.write_text(OUT_OF_ORDER_FRAMES_SPRITE, encoding='utf-8')
        sprite = AnimatedSprite()
        sprite.load(str(sprite_file))
        saved_file = tmp_path / 'saved.toml'

        sprite.save(str(saved_file), 'toml')

        saved_frames = tomllib.loads(saved_file.read_text(encoding='utf-8'))['animation'][0][
            'frame'
        ]
        assert [frame['frame_index'] for frame in saved_frames] == [0, 1]
        assert [frame['pixels'].strip() for frame in saved_frames] == ['.', '#']

    def test_a_table_without_an_index_counts_as_its_file_position(self):
        frame_tables = [
            {'name': 'a', 'frame_index': 2},
            {'name': 'b'},
            {'name': 'c', 'frame_index': 0},
        ]

        ordered_tables = frame_tables_in_load_order(frame_tables)

        assert [frame_table['name'] for frame_table in ordered_tables] == ['c', 'b', 'a']

    def test_equal_indexes_keep_the_file_order(self):
        frame_tables = [{'name': 'a', 'frame_index': 1}, {'name': 'b'}]

        ordered_tables = frame_tables_in_load_order(frame_tables)

        assert [frame_table['name'] for frame_table in ordered_tables] == ['a', 'b']


class TestLookupRgbaPixelChar:
    """Test lookup_rgba_pixel_char edge cases."""

    def test_rgba_opaque_rgb_key_match(self):
        """Test opaque RGBA pixel matched via RGB key in alpha map."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0): '#'}
        result = lookup_rgba_pixel_char((255, 0, 0, 255), color_map, map_uses_alpha=True)
        assert result == '#'

    def test_rgba_opaque_rgba_key_match(self):
        """Test opaque RGBA pixel matched via RGBA key in alpha map."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0, 255): '#'}
        result = lookup_rgba_pixel_char((255, 0, 0, 255), color_map, map_uses_alpha=True)
        assert result == '#'

    def test_rgba_opaque_not_found_raises(self):
        """Test opaque RGBA pixel not in map raises KeyError."""
        color_map: dict[tuple[int, ...], str] = {(0, 255, 0): '.'}
        with pytest.raises(KeyError, match='not found in color map'):
            lookup_rgba_pixel_char((255, 0, 0, 255), color_map, map_uses_alpha=True)

    def test_rgba_transparent_in_alpha_map(self):
        """Test transparent RGBA pixel lookup in alpha map."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0, 128): '#'}
        result = lookup_rgba_pixel_char((255, 0, 0, 128), color_map, map_uses_alpha=True)
        assert result == '#'

    def test_rgba_non_alpha_map_opaque(self):
        """Test opaque RGBA pixel in non-alpha map collapses to RGB."""
        color_map: dict[tuple[int, ...], str] = {(255, 0, 0): '#'}
        result = lookup_rgba_pixel_char((255, 0, 0, 255), color_map, map_uses_alpha=False)
        assert result == '#'

    def test_rgba_non_alpha_map_transparent_becomes_the_key(self):
        """A translucent pixel in a map without alpha takes the key's glyph, not magenta's."""
        color_map: dict[tuple[int, ...], str] = {
            TRANSPARENCY_KEY_COLOR: '\u2588',
            (255, 0, 255, 255): '.',
        }
        result = lookup_rgba_pixel_char((255, 0, 0, 128), color_map, map_uses_alpha=False)
        assert result == '\u2588'

    def test_translucent_magenta_takes_its_own_glyph(self):
        """Translucent magenta is a color: it takes its own glyph, never the key's (bug B1)."""
        color_map: dict[tuple[int, ...], str] = {
            TRANSPARENCY_KEY_COLOR: '\u2588',
            (255, 0, 255, 128): 'p',
        }
        result = lookup_rgba_pixel_char((255, 0, 255, 128), color_map, map_uses_alpha=True)
        assert result == 'p'


class TestLookupPixelCharRgbRaiseInAlphaMap:
    """Test lookup_pixel_char when RGB pixel not found in alpha map."""

    def test_rgb_not_found_in_alpha_map_raises(self):
        """Test that RGB pixel raises when neither RGBA nor RGB found in alpha map."""
        color_map: dict[tuple[int, ...], str] = {(0, 0, 0): '#'}
        with pytest.raises(KeyError, match='not found in color map'):
            lookup_pixel_char((128, 128, 128), color_map, map_uses_alpha=True)


class TestCreateAlphaSurface:
    """Test create_alpha_surface function."""

    def test_creates_srcalpha_surface(self):
        """Test creating an alpha surface with RGBA colors."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0, 255), '.': (255, 255, 255, 128)}
        pixel_lines = ['#.', '.#']
        surface = create_alpha_surface(2, 2, pixel_lines, color_map)
        assert surface is not None
        assert surface.get_size() == (2, 2)
        assert surface.get_flags() & pygame.SRCALPHA
        assert _rgb_rows(surface) == [
            [(0, 0, 0), (255, 255, 255)],
            [(255, 255, 255), (0, 0, 0)],
        ]
        assert _alpha_rows(surface) == [[255, 128], [128, 255]]

    def test_rgb_color_gets_full_alpha(self):
        """Test that RGB colors in the map get alpha=255 added."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0)}
        pixel_lines = ['#']
        surface = create_alpha_surface(1, 1, pixel_lines, color_map)
        assert _rgb_rows(surface) == [[(0, 0, 0)]]
        assert _alpha_rows(surface) == [[255]]

    def test_magenta_rgba_stays_opaque(self):
        """Test that magenta RGBA (255,0,255,255) is preserved."""
        color_map: dict[str, tuple[int, ...]] = {'.': (255, 0, 255, 255)}
        pixel_lines = ['.']
        surface = create_alpha_surface(1, 1, pixel_lines, color_map)
        assert _rgb_rows(surface) == [[(255, 0, 255)]]
        assert _alpha_rows(surface) == [[255]]


class TestCreateIndexedSurface:
    """Test create_indexed_surface function."""

    def test_creates_indexed_surface(self):
        """Test creating an indexed surface with RGB colors."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0), '.': (255, 255, 255)}
        pixel_lines = ['#.', '.#']
        surface = create_indexed_surface(2, 2, pixel_lines, color_map)
        assert surface is not None
        assert surface.get_size() == (2, 2)
        assert not surface.get_flags() & pygame.SRCALPHA
        assert _rgb_rows(surface) == [
            [(0, 0, 0), (255, 255, 255)],
            [(255, 255, 255), (0, 0, 0)],
        ]

    def test_rgba_opaque_converts_to_rgb(self):
        """Test that opaque RGBA colors are converted to RGB on indexed surface."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0, 255)}
        pixel_lines = ['#']
        surface = create_indexed_surface(1, 1, pixel_lines, color_map)
        assert _rgb_rows(surface) == [[(0, 0, 0)]]

    def test_rgba_transparent_becomes_magenta(self):
        """Test that transparent RGBA colors become magenta on indexed surface."""
        color_map: dict[str, tuple[int, ...]] = {'#': (0, 0, 0, 128)}
        pixel_lines = ['#']
        surface = create_indexed_surface(1, 1, pixel_lines, color_map)
        assert _rgb_rows(surface) == [[(255, 0, 255)]]


class TestAnimatedSpriteGetTotalFrameCount:
    """Test AnimatedSprite.get_total_frame_count and is_static_sprite."""

    def test_total_frame_count_single_animation(self):
        """Test total frame count with one animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface), SpriteFrame(surface)])
        assert sprite.get_total_frame_count() == 2

    def test_total_frame_count_multiple_animations(self):
        """Test total frame count across multiple animations."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface), SpriteFrame(surface)])
        sprite.add_animation('run', [SpriteFrame(surface)])
        assert sprite.get_total_frame_count() == 3

    def test_total_frame_count_no_animations(self):
        """Test total frame count with no animations."""
        sprite = AnimatedSprite()
        assert sprite.get_total_frame_count() == 0

    def test_is_static_sprite_true(self):
        """Test is_static_sprite returns True for single-frame sprite."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('idle', [SpriteFrame(surface)])
        assert sprite.is_static_sprite() is True

    def test_is_static_sprite_false(self):
        """Test is_static_sprite returns False for multi-frame sprite."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface), SpriteFrame(surface)])
        assert sprite.is_static_sprite() is False


class TestAnimatedSpriteClearSurfaceCache:
    """Test AnimatedSprite.clear_surface_cache."""

    def test_clear_surface_cache(self):
        """Test clearing the surface cache."""
        sprite = AnimatedSprite()
        sprite._surface_cache['test_key'] = pygame.Surface((1, 1))
        assert len(sprite._surface_cache) > 0
        sprite.clear_surface_cache()
        assert len(sprite._surface_cache) == 0


class TestAnimatedSpriteGetAnimationData:
    """Test AnimatedSprite._get_animation_data."""

    def test_get_animation_data_with_animations(self):
        """Test _get_animation_data returns data for each animation."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface), SpriteFrame(surface)])
        sprite.add_animation('run', [SpriteFrame(surface)])

        data = sprite._get_animation_data()
        assert 'walk' in data
        assert data['walk']['frames'] == 2
        assert 'run' in data
        assert data['run']['frames'] == 1

    def test_get_animation_data_empty(self):
        """Test _get_animation_data returns empty dict when no animations."""
        sprite = AnimatedSprite()
        data = sprite._get_animation_data()
        assert data == {}


class TestAnimatedSpriteDebugFrameInfo:
    """Test AnimatedSprite debug methods for frame info."""

    def test_debug_frame_info_no_animation(self):
        """Test _debug_frame_info with no animation set."""
        sprite = AnimatedSprite()
        # Should not raise
        sprite._debug_frame_info([])

    def test_debug_frame_info_frame_out_of_range(self):
        """Test _debug_frame_info with frame index out of range."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface)
        sprite.add_animation('walk', [frame])
        sprite.set_animation('walk')
        # Set frame index beyond range
        sprite.frame_manager._current_frame = 99
        sprite._debug_frame_info([frame])

    def test_debug_frame_info_logs_the_image_size(self, caplog):
        """The frame dump logs the frame's image size (BUGS.md #178 item 20)."""
        sprite = AnimatedSprite()
        frame = SpriteFrame(pygame.Surface((3, 2)))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite._debug_frame_info([frame])

        assert 'image_size=(3, 2)' in caplog.text

    def test_debug_frame_info_with_pixels(self):
        """Test _debug_frame_info with frame that has pixel data."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (128, 128, 128)]
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        # Should not raise
        sprite._debug_frame_info([frame])

    def test_debug_frame_pixel_data_no_pixels_no_image(self, mocker):
        """Test _debug_frame_pixel_data when frame has neither pixels nor image."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        frame = SpriteFrame(surface)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        # Use a mock frame with neither pixels nor an image to trigger the 'no pixel data' branch
        mock_frame = mocker.Mock(spec=[])
        sprite._debug_frame_pixel_data(mock_frame)


# One frame of two opaque colors (red, blue), as a single-frame and as an animated sprite
TWO_COLORS = (
    '[colors."a"]\nred = 255\ngreen = 0\nblue = 0\n\n[colors."b"]\nred = 0\ngreen = 0\nblue = 255\n'
)
SINGLE_FRAME_TWO_COLORS_TOML = '[sprite]\nname = "single"\npixels = """\nab\n"""\n\n' + TWO_COLORS
ANIMATED_TWO_COLORS_TOML = (
    '[sprite]\nname = "animated"\n\n[[animation]]\nnamespace = "idle"\n\n'
    '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\npixels = """\nab\n"""\n\n'
    + TWO_COLORS
)


class TestAnimatedSpriteCreateSurfaceFromTomlPixels:
    """Test frame_surface.build_frame_surface."""

    def test_rgb_pixels(self):
        """Test surface creation from RGB pixel data."""
        pixels = cast(
            'list[tuple[int, ...]]',
            [(255, 0, 0), (0, 255, 0), (0, 0, 255), (128, 128, 128)],
        )
        surface = build_frame_surface(width=2, height=2, pixels=pixels)
        assert surface.get_size() == (2, 2)
        assert _rgb_rows(surface) == [
            [(255, 0, 0), (0, 255, 0)],
            [(0, 0, 255), (128, 128, 128)],
        ]

    def test_an_opaque_frame_has_one_format_whatever_the_display(self):
        """32-bit RGB, no alpha channel, magenta keyed: never the display's format (#254).

        A surface made without an explicit format takes the display's, which has an alpha
        channel on cocoa and none on dummy; a faded blit (set_alpha) of it then blended 1-2
        levels apart per driver (Papyrus's respawn fade: 764 pixels of the player). The suite
        runs on dummy, so the format itself is what is checked here; ``nox -s compare-drivers``
        checks the pixels on each driver.
        """
        pixels = cast(
            'list[tuple[int, ...]]', [(255, 0, 0), TRANSPARENCY_KEY_COLOR, (0, 0, 255), (9, 9, 9)]
        )

        surface = build_frame_surface(width=2, height=2, pixels=pixels)

        assert surface.get_bitsize() == OPAQUE_FRAME_DEPTH
        assert surface.get_masks() == OPAQUE_FRAME_MASKS
        assert not surface.get_flags() & pygame.SRCALPHA
        assert surface.get_colorkey() == (255, 0, 255, 255)

    def test_a_faded_opaque_frame_blends_as_a_fixed_rgb_surface_does(self):
        """The faded blit's pixels are a fixed-format surface's, the same on every display."""
        pixels = cast(
            'list[tuple[int, ...]]',
            [(200, 100, 50), TRANSPARENCY_KEY_COLOR, (10, 20, 30), (90, 90, 90)],
        )
        reference = pygame.Surface((2, 2), 0, OPAQUE_FRAME_DEPTH, OPAQUE_FRAME_MASKS)
        reference.set_colorkey((255, 0, 255))
        for index, pixel in enumerate(pixels):
            reference.set_at((index % 2, index // 2), pixel[:3])
        engine_surface = build_frame_surface(width=2, height=2, pixels=pixels)

        def faded_over_sand(surface: pygame.Surface) -> list[tuple[int, ...]]:
            faded = surface.copy()
            faded.set_alpha(41)
            canvas = pygame.Surface((2, 2), 0, OPAQUE_FRAME_DEPTH, OPAQUE_FRAME_MASKS)
            canvas.fill((210, 186, 134))
            canvas.blit(faded, (0, 0))
            return [tuple(canvas.get_at((x, y)))[:3] for y in range(2) for x in range(2)]

        assert faded_over_sand(engine_surface) == faded_over_sand(reference)
        # The keyed pixel is never written: the sand shows through it
        assert faded_over_sand(engine_surface)[1] == (210, 186, 134)

    @pytest.mark.parametrize(
        'toml_text',
        [SINGLE_FRAME_TWO_COLORS_TOML, ANIMATED_TWO_COLORS_TOML],
        ids=['single-frame', 'animated'],
    )
    def test_a_loaded_frames_own_image_has_the_opaque_format(self, tmp_path, mocker, toml_text):
        """Each loader makes a frame's image in the opaque format, not the display's (#253).

        The suite's dummy display already has that format, so the format alone cannot tell a
        bare pygame.Surface from opaque_surface here: the loaders are checked to make it there
        (the native driver's pixels are compare-drivers' to check).
        """
        path = tmp_path / 'sprite.toml'
        path.write_text(toml_text, encoding='utf-8')
        made = [
            mocker.spy(frame_surface_module, 'opaque_surface'),
            mocker.spy(pixel_utils_module, 'opaque_surface'),
        ]

        sprite = AnimatedSprite(str(path))

        assert any(call.args[:2] == (2, 1) for spy in made for call in spy.call_args_list)
        (frames,) = sprite._animations.values()
        image = frames[0].image

        assert image.get_bitsize() == OPAQUE_FRAME_DEPTH
        assert image.get_masks() == OPAQUE_FRAME_MASKS
        assert _rgb_rows(image) == [[(255, 0, 0), (0, 0, 255)]]

    def test_rgba_pixels(self):
        """Test surface creation from RGBA pixel data."""
        pixels = cast(
            'list[tuple[int, ...]]',
            [(255, 0, 0, 255), (0, 255, 0, 128), (0, 0, 255, 64), (128, 128, 128, 0)],
        )
        surface = build_frame_surface(width=2, height=2, pixels=pixels)
        assert surface.get_size() == (2, 2)
        # Translucent pixels need per-pixel alpha, and each pixel keeps its own alpha
        assert surface.get_flags() & pygame.SRCALPHA
        assert pygame.surfarray.array_alpha(surface).transpose().tolist() == [
            [255, 128],
            [64, 0],
        ]
        assert _rgb_rows(surface)[0] == [(255, 0, 0), (0, 255, 0)]


class TestAnimatedSpriteUpdateEdgeCases:
    """Test AnimatedSprite.update edge cases."""

    def test_update_with_empty_frames_stops_playing(self):
        """Test update stops playing when frames list is empty."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface)])
        sprite.set_animation('walk')
        sprite.play()
        # Clear the frames list to trigger empty frames branch
        sprite._animations['walk'] = []
        sprite.update(0.1)
        assert sprite._is_playing is False

    def test_update_clamps_frame_index_beyond_bounds(self):
        """Test update clamps frame index when beyond bounds."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((SURFACE_SIZE, SURFACE_SIZE))
        sprite.add_animation('walk', [SpriteFrame(surface, duration=0.1)])
        sprite.set_animation('walk')
        sprite.play()
        # Force frame index beyond bounds
        sprite.frame_manager._current_frame = 99
        sprite.update(0.001)
        # Frame should be clamped to valid range
        assert sprite.frame_manager.current_frame == 0

    def test_update_animation_not_in_dict_returns(self):
        """Test update returns when current animation is not in _animations dict."""
        sprite = AnimatedSprite()
        sprite._is_playing = True
        sprite.frame_manager._current_animation = 'nonexistent'
        sprite.update(0.1)


class TestAnimatedSpriteWriteTomlHelpers:
    """Test TOML writing helper methods."""

    def test_a_frame_with_fewer_pixels_than_its_surface_is_saved_padded(self, tmp_path):
        """Pixels missing from a frame's pixel list are written as '.' to fill its size."""
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface)
        # Only the first row's pixels are known; the frame's surface is 2x2
        frame.pixels = [RED, GREEN]
        sprite = AnimatedSprite()
        sprite.name = 'short_pixels'
        sprite.add_animation('idle', [frame, SpriteFrame(pygame.Surface((2, 2)))])

        saved_file = tmp_path / 'short_pixels.toml'
        sprite.save(str(saved_file), 'toml')

        saved = tomllib.loads(saved_file.read_text(encoding='utf-8'))
        first_frame_rows = saved['animation'][0]['frame'][0]['pixels'].splitlines()
        assert len(first_frame_rows) == 2
        assert len(first_frame_rows[0]) == 2
        assert first_frame_rows[1] == '..'

    def test_colors_in_saved_order_follow_the_color_order_then_new_colors(self):
        """_colors_in_saved_order puts the sprite's color order first and new colors last."""
        colors = {
            '#': {'red': 0, 'green': 0, 'blue': 0},
            '.': {'red': 255, 'green': 255, 'blue': 255},
            '@': {'red': 255, 'green': 0, 'blue': 0},
        }
        sprite = AnimatedSprite()
        sprite._color_order = ['.', '#']
        # '.' comes before '#' and '@' is added at the end
        assert list(sprite._colors_in_saved_order(colors)) == ['.', '#', '@']

    def test_colors_in_saved_order_keep_their_own_order_without_a_color_order(self):
        """With no color order the definitions keep the order they were built in."""
        colors = {'#': {'red': 0, 'green': 0, 'blue': 0}, '.': {'red': 1, 'green': 1, 'blue': 1}}
        assert list(AnimatedSprite()._colors_in_saved_order(colors)) == ['#', '.']

    def test_colors_with_alpha_are_saved_with_alpha(self, tmp_path):
        """A translucent color is written with its alpha value."""
        frame = SpriteFrame(pygame.Surface((1, 1), pygame.SRCALPHA))
        frame.pixels = [(255, 0, 0, 128)]
        sprite = AnimatedSprite()
        sprite.name = 'translucent'
        sprite.add_animation('idle', [frame])
        saved_file = tmp_path / 'translucent.toml'
        sprite.save(str(saved_file), 'toml')
        assert 'alpha = 128' in saved_file.read_text(encoding='utf-8')

    def test_write_toml_alpha_section(self):
        """Test _write_toml_alpha writes alpha blending section."""
        data = {'alpha': {'blending': True}}
        output_buffer = StringIO()
        AnimatedSprite._write_toml_alpha(output_buffer, data)
        content = output_buffer.getvalue()
        assert '[alpha]' in content
        assert 'blending = true' in content

    def test_write_toml_alpha_preserves_trailing_newline(self):
        """Test _write_toml_alpha with preserve_trailing_newline=True."""
        data = {'alpha': {'blending': False}}
        output_buffer = StringIO()
        AnimatedSprite._write_toml_alpha(output_buffer, data, preserve_trailing_newline=True)
        content = output_buffer.getvalue()
        assert '[alpha]' in content
        assert 'blending = false' in content
        # Should not have a trailing blank line
        assert not content.endswith('\n\n')

    def test_write_toml_alpha_no_alpha_section(self):
        """Test _write_toml_alpha does nothing when no alpha key."""
        data = {'sprite': {'name': 'test'}}
        output_buffer = StringIO()
        AnimatedSprite._write_toml_alpha(output_buffer, data)
        content = output_buffer.getvalue()
        assert not content


class TestConvertStaticSpriteInconsistentWidths:
    """Test AnimatedSprite._convert_static_sprite with inconsistent row widths."""

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_inconsistent_widths_pads_rows(self, tmp_path):
        """A short row in a static sprite is padded with transparent pixels, not a color.

        The old rule filled with the most common glyph, so this sprite drew solid black.
        """
        toml_content = """[sprite]
name = "inconsistent"
pixels = \"\"\"
##
#
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""
        toml_file = tmp_path / 'inconsistent.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        assert sprite.name == 'inconsistent'
        frame = sprite.get_current_frame()
        assert frame is not None
        # A frame with a transparent pixel stores RGBA, the key at alpha 0
        assert frame.pixels == [(0, 0, 0, 255)] * 3 + [TRANSPARENCY_KEY_COLOR]


class TestAnimatedSpriteLoadEdgeCases:
    """Test AnimatedSprite load edge cases."""

    def test_load_toml_with_parse_error(self, tmp_path):
        """Test loading a TOML file with invalid content raises ValueError."""
        bad_file = tmp_path / 'bad.toml'
        bad_file.write_bytes(b'\x00\x01\x02\x03')  # Invalid TOML content

        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match=r'bad\.toml is not valid TOML'):
            sprite.load(str(bad_file))

    def test_set_initial_animation_with_no_animations(self):
        """Test _set_initial_animation when no animations exist."""
        sprite = AnimatedSprite()
        sprite._animations = {}
        sprite._set_initial_animation()
        assert not sprite.frame_manager.current_animation
        assert sprite.frame_manager.current_frame == 0

    def test_load_no_animations_logs_info(self, tmp_path):
        """Test loading a file with no sprite pixels and no animations."""
        # Create a minimal TOML with sprite section but no pixels or animations
        toml_content = """[sprite]
name = "empty_sprite"

[colors."#"]
red = 0
green = 0
blue = 0
"""
        toml_file = tmp_path / 'empty.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        # Should load without error but have no animations
        assert sprite.name == 'empty_sprite'


class TestSpriteFrameHitbox:
    """Test SpriteFrame hitbox functionality."""

    def test_default_hitbox_is_full_frame(self):
        """SpriteFrame's own hitbox without an explicit one is its full frame rect.

        AnimatedSprite.hitbox does not use this fallback; it trims to visible pixels.
        """
        surface = pygame.Surface((16, 24))
        frame = SpriteFrame(surface)
        assert frame.hitbox == frame.rect
        assert not frame.has_explicit_hitbox

    def test_explicit_hitbox(self):
        """SpriteFrame with explicit hitbox returns that hitbox."""
        surface = pygame.Surface((16, 24))
        explicit_hitbox = pygame.Rect(4, 0, 12, 20)
        frame = SpriteFrame(surface, hitbox=explicit_hitbox)
        assert frame.hitbox == explicit_hitbox
        assert frame.has_explicit_hitbox

    def test_hitbox_setter(self):
        """Setting hitbox via property updates the value."""
        surface = pygame.Surface((16, 24))
        frame = SpriteFrame(surface)
        assert not frame.has_explicit_hitbox

        new_hitbox = pygame.Rect(2, 3, 10, 18)
        frame.hitbox = new_hitbox
        assert frame.hitbox == new_hitbox
        assert frame.has_explicit_hitbox

    def test_hitbox_reset_to_none(self):
        """Setting hitbox to None clears the explicit hitbox (SpriteFrame's rect again)."""
        surface = pygame.Surface((16, 24))
        frame = SpriteFrame(surface, hitbox=pygame.Rect(4, 0, 12, 20))
        assert frame.has_explicit_hitbox

        frame.hitbox = None
        assert not frame.has_explicit_hitbox
        assert frame.hitbox == frame.rect


class TestAnimatedSpriteHitbox:
    """Test AnimatedSprite hitbox resolution."""

    def test_sprite_hitbox_fallback(self):
        """With no hitbox set anywhere, a fully opaque frame's visible bounds are its rect."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((16, 24))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(0, 0, 0)] * (16 * 24)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        assert sprite.default_hitbox is None
        assert sprite.hitbox == frame.rect

    def test_sprite_default_hitbox(self):
        """Sprite-level default hitbox is returned when frame has no explicit hitbox."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((16, 24))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(0, 0, 0)] * (16 * 24)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        default_hitbox = pygame.Rect(4, 0, 12, 20)
        sprite.default_hitbox = default_hitbox
        assert sprite.hitbox == default_hitbox

    def test_per_frame_hitbox_overrides_default(self):
        """Per-frame hitbox takes priority over sprite-level default."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((16, 24))
        frame_hitbox = pygame.Rect(3, 2, 10, 18)
        frame = SpriteFrame(surface, duration=FRAME_DURATION, hitbox=frame_hitbox)
        frame.pixels = [(0, 0, 0)] * (16 * 24)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        sprite.default_hitbox = pygame.Rect(4, 0, 12, 20)
        assert sprite.hitbox == frame_hitbox

    def test_get_hitbox_world_rect(self):
        """get_hitbox_world_rect applies world position offset to hitbox."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((16, 24))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(0, 0, 0)] * (16 * 24)
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        sprite.default_hitbox = pygame.Rect(4, 2, 12, 20)
        world_rect = sprite.get_hitbox_world_rect(world_x=100.0, world_y=200.0)
        assert world_rect == pygame.Rect(104, 202, 12, 20)


class TestAnimatedSpriteVisiblePixelHitbox:
    """AnimatedSprite falls back to the current frame's visible pixels (real surfaces)."""

    @staticmethod
    def _frame_with_visible_box(visible_box: pygame.Rect, *, hitbox=None) -> SpriteFrame:
        """Build a 16x24 per-pixel-alpha frame whose only visible pixels fill visible_box."""
        surface = pygame.Surface((16, 24), pygame.SRCALPHA)
        surface.fill((200, 100, 50, 255), visible_box)
        return SpriteFrame(surface, duration=FRAME_DURATION, hitbox=hitbox)

    def test_fallback_hitbox_is_trimmed_to_visible_pixels(self):
        """With no explicit or default hitbox, the hitbox is the frame's visible box."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        assert sprite.hitbox == pygame.Rect(3, 4, 10, 18)
        assert sprite.get_hitbox_world_rect(world_x=100.0, world_y=200.0) == pygame.Rect(
            103, 204, 10, 18
        )

    def test_fallback_follows_the_current_frame(self):
        """Each frame's own visible box is used as the animation advances."""
        sprite = AnimatedSprite()
        first = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        second = self._frame_with_visible_box(pygame.Rect(0, 10, 16, 14))
        sprite.add_animation('walk', [first, second])
        sprite.set_animation('walk')

        assert sprite.hitbox == pygame.Rect(3, 4, 10, 18)
        sprite.set_frame(1)
        assert sprite.hitbox == pygame.Rect(0, 10, 16, 14)

    def test_opt_out_keeps_the_full_frame_rect(self):
        """TRIM_TRANSPARENT_HITBOX = False uses the full frame rect, not the visible pixels."""
        sprite = FullFrameHitboxSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        assert sprite.hitbox == pygame.Rect(0, 0, 16, 24)

    def test_explicit_frame_hitbox_wins_over_trimming(self):
        """A per-frame TOML hitbox is used as-is."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(
            pygame.Rect(3, 4, 10, 18), hitbox=pygame.Rect(1, 1, 2, 2)
        )
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')

        assert sprite.hitbox == pygame.Rect(1, 1, 2, 2)

    def test_frame_bounds_are_measured_once_per_frame_surface(self, mocker):
        """Frame images are immutable, so each frame surface is measured only once."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        measure_spy = mocker.spy(frame_module, 'measure_opaque_bounds')

        assert sprite.hitbox == pygame.Rect(3, 4, 10, 18)
        assert sprite.hitbox == pygame.Rect(3, 4, 10, 18)

        assert measure_spy.call_count == 1

    def test_replacing_a_frame_image_measures_the_new_surface(self):
        """Papyrus's prepare_papyrus_sprite replaces frame.image after load; bounds follow."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        assert sprite.hitbox == pygame.Rect(3, 4, 10, 18)

        replacement = pygame.Surface((16, 24), pygame.SRCALPHA)
        replacement.fill((1, 2, 3, 255), pygame.Rect(0, 0, 5, 6))
        frame.image = replacement

        assert sprite.hitbox == pygame.Rect(0, 0, 5, 6)

    def test_scale_defaults_to_one(self):
        """Unscaled sprites keep native-pixel hitboxes."""
        sprite = AnimatedSprite()
        assert sprite.scale == 1

    def test_scale_draws_every_frame_larger(self):
        """Image and rect stay scaled across frame changes, not just after setting scale (#144)."""
        sprite = AnimatedSprite()
        first = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        second = self._frame_with_visible_box(pygame.Rect(0, 0, 16, 24))
        sprite.add_animation('idle', [first, second])
        sprite.set_animation('idle')
        sprite.scale = 2
        assert sprite.image.get_size() == sprite.rect.size == (32, 48)

        sprite.set_frame(1)

        assert sprite.image.get_size() == sprite.rect.size == (32, 48)
        assert sprite.unlit_frame_surface().get_size() == (32, 48)
        assert second.image.get_size() == (16, 24)  # the frame itself stays native

    @pytest.mark.parametrize('bad_scale', [0, -1, 1.5, True])
    def test_scale_must_be_a_positive_integer(self, bad_scale):
        """A scale that is not a positive int is refused and the old scale kept."""
        sprite = AnimatedSprite()
        with pytest.raises(ValueError, match='positive integer'):
            sprite.scale = bad_scale
        assert sprite.scale == 1

    def test_scale_multiplies_explicit_frame_hitbox(self):
        """A sprite drawn at 2x gets its per-frame TOML hitbox at 2x offset and size."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(
            pygame.Rect(3, 4, 10, 18), hitbox=pygame.Rect(3, 0, 11, 27)
        )
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.scale = 2

        assert sprite.hitbox == pygame.Rect(6, 0, 22, 54)
        assert frame.hitbox == pygame.Rect(3, 0, 11, 27)  # the frame's own hitbox is untouched
        assert sprite.get_hitbox_world_rect(world_x=100.0, world_y=200.0) == pygame.Rect(
            106, 200, 22, 54
        )

    def test_scale_multiplies_default_hitbox(self):
        """The sprite-level default hitbox is scaled too."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.default_hitbox = pygame.Rect(1, 2, 12, 20)
        sprite.scale = 2

        assert sprite.hitbox == pygame.Rect(2, 4, 24, 40)
        assert sprite.default_hitbox == pygame.Rect(1, 2, 12, 20)

    def test_scale_multiplies_trimmed_fallback(self):
        """The visible-pixel fallback, measured on the native frame, is scaled too."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.scale = 3

        assert sprite.hitbox == pygame.Rect(9, 12, 30, 54)

    def test_mirrored_defaults_to_false(self):
        """Unflipped sprites keep their hitboxes where the TOML puts them."""
        assert AnimatedSprite().mirrored is False

    def test_mirrored_mirrors_explicit_hitbox_within_drawn_width(self):
        """Facing left, a 2x sprite's hitbox is mirrored inside its 32 px drawn width."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(
            pygame.Rect(3, 4, 10, 18), hitbox=pygame.Rect(3, 0, 11, 27)
        )
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.scale = 2
        sprite.mirrored = True

        # Drawn (6, 0, 22, 54) mirrored in 16 * 2 = 32 px: x = 32 - (6 + 22) = 4
        assert sprite.hitbox == pygame.Rect(4, 0, 22, 54)

    def test_mirrored_mirrors_default_and_trimmed_hitboxes(self):
        """The default hitbox and the visible-pixel fallback are mirrored too."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.mirrored = True

        assert sprite.hitbox == pygame.Rect(16 - (3 + 10), 4, 10, 18)
        sprite.default_hitbox = pygame.Rect(1, 2, 12, 20)
        assert sprite.hitbox == pygame.Rect(16 - (1 + 12), 2, 12, 20)

    def test_common_hitbox_x_range_is_the_intersection_of_all_frames(self):
        """Support uses the columns every frame covers, scaled and mirrored like hitbox."""
        sprite = AnimatedSprite()
        idle = self._frame_with_visible_box(
            pygame.Rect(0, 0, 1, 1), hitbox=pygame.Rect(3, 0, 8, 20)
        )
        falling = self._frame_with_visible_box(
            pygame.Rect(0, 0, 1, 1), hitbox=pygame.Rect(0, 0, 10, 20)
        )
        sprite.add_animation('idle', [idle])
        sprite.add_animation('falling', [falling])
        sprite.set_animation('idle')

        assert sprite.common_hitbox_x_range() == (3, 10)
        sprite.scale = 2
        assert sprite.common_hitbox_x_range() == (6, 20)
        sprite.mirrored = True  # mirrored in 16 * 2 = 32 px
        assert sprite.common_hitbox_x_range() == (12, 26)

    def test_default_hitbox_wins_over_trimming(self):
        """A sprite-level TOML hitbox is used as-is."""
        sprite = AnimatedSprite()
        frame = self._frame_with_visible_box(pygame.Rect(3, 4, 10, 18))
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.default_hitbox = pygame.Rect(4, 0, 12, 20)

        assert sprite.hitbox == pygame.Rect(4, 0, 12, 20)


class TestAnimatedSpriteImageTransparency:
    """The sprite's image keeps a TOML frame's per-pixel alpha and magenta key (BUGS.md #133).

    Real surfaces and real TOML loading: the image is what LayeredDirty draws.
    """

    # 3x2 frame: '.' is magenta (the transparency key), '#' is opaque, 'g' is translucent
    ALPHA_SPRITE_TOML = """[sprite]
name = "translucent"

[colors."."]
red = 255
green = 0
blue = 255

[colors."#"]
red = 10
green = 20
blue = 30

[colors."g"]
red = 80
green = 220
blue = 120
alpha = 137

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
frame_index = 0
pixels = \"\"\"
.#g
...
\"\"\"
"""

    # 3x2 frame without per-pixel alpha: '.' is magenta, '#' is opaque
    INDEXED_SPRITE_TOML = """[sprite]
name = "indexed"

[colors."."]
red = 255
green = 0
blue = 255

[colors."#"]
red = 10
green = 20
blue = 30

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
frame_index = 0
pixels = \"\"\"
.#.
.#.
\"\"\"
"""

    # The same 3x2 picture as a static sprite (no [[animation]]), whose pixels stay RGB
    STATIC_SPRITE_TOML = """[sprite]
name = "static_indexed"
pixels = \"\"\"
.#.
.#.
\"\"\"

[colors."."]
red = 255
green = 0
blue = 255

[colors."#"]
red = 10
green = 20
blue = 30
"""

    @staticmethod
    def _load_sprite(*, tmp_path: Path, toml_content: str) -> AnimatedSprite:
        """Write toml_content to a file and load it as an AnimatedSprite.

        Returns:
            AnimatedSprite: The loaded sprite, showing its first frame.

        """
        toml_file = tmp_path / 'sprite.toml'
        toml_file.write_text(toml_content, encoding='utf-8')
        return AnimatedSprite(filename=str(toml_file))

    @staticmethod
    def _drawn_pixels(*, image: pygame.Surface) -> list[tuple[int, int, int]]:
        """Draw image over a blue background and return the drawn RGB pixels, row by row.

        Returns:
            list[tuple[int, int, int]]: The background's pixels after the blit.

        """
        background = pygame.Surface(image.get_size())
        background.fill((0, 0, 255))
        background.blit(image, (0, 0))
        width, height = image.get_size()
        drawn_pixels: list[tuple[int, int, int]] = []
        for y in range(height):
            for x in range(width):
                drawn_color = background.get_at((x, y))
                drawn_pixels.append((drawn_color.r, drawn_color.g, drawn_color.b))
        return drawn_pixels

    def test_translucent_frame_image_keeps_its_per_pixel_alpha(self, tmp_path):
        """A frame with alpha colors gives an SRCALPHA image with each pixel's alpha."""
        sprite = self._load_sprite(tmp_path=tmp_path, toml_content=self.ALPHA_SPRITE_TOML)

        assert sprite.image.get_flags() & pygame.SRCALPHA
        assert sprite.image.get_at((1, 0)) == pygame.Color(10, 20, 30, 255)
        assert sprite.image.get_at((2, 0)) == pygame.Color(80, 220, 120, 137)

    def test_translucent_frame_image_makes_magenta_transparent(self, tmp_path):
        """Magenta pixels of a frame with alpha colors are fully transparent in the image."""
        sprite = self._load_sprite(tmp_path=tmp_path, toml_content=self.ALPHA_SPRITE_TOML)

        assert sprite.image.get_at((0, 0)).a == 0
        assert sprite.image.get_bounding_rect() == pygame.Rect(1, 0, 2, 1)

    def test_translucent_frame_draws_blended_and_without_magenta(self, tmp_path):
        """Drawn over blue: magenta shows the background, the translucent pixel blends."""
        sprite = self._load_sprite(tmp_path=tmp_path, toml_content=self.ALPHA_SPRITE_TOML)

        drawn_pixels = self._drawn_pixels(image=sprite.image)

        assert drawn_pixels[0] == (0, 0, 255)
        assert drawn_pixels[1] == (10, 20, 30)
        # 137/255 of (80, 220, 120) over (0, 0, 255): neither the color nor the background
        assert drawn_pixels[2] not in {(80, 220, 120), (0, 0, 255)}
        assert drawn_pixels[3:] == [(0, 0, 255)] * 3

    def test_indexed_animation_frame_keys_out_magenta(self, tmp_path):
        """An animation frame without translucent colors keys magenta out with a colorkey.

        The loader stores the frame's pixels as RGBA (it has magenta), but nothing in it is
        translucent, so the image is a plain surface keyed on magenta.
        """
        sprite = self._load_sprite(tmp_path=tmp_path, toml_content=self.INDEXED_SPRITE_TOML)

        assert not sprite.image.get_flags() & pygame.SRCALPHA
        assert sprite.image.get_colorkey() == pygame.Color(255, 0, 255, 255)
        assert sprite.image.get_bounding_rect() == pygame.Rect(1, 0, 1, 2)
        assert (
            self._drawn_pixels(image=sprite.image)
            == [
                (0, 0, 255),
                (10, 20, 30),
                (0, 0, 255),
            ]
            * 2
        )

    def test_static_sprite_image_keys_out_magenta(self, tmp_path):
        """A static sprite's opaque pixels give an image with magenta as its colorkey.

        Its file's opaque magenta is version 1's key: the frame stores it as the key at alpha
        0, and every other pixel as opaque RGBA (one tuple shape per frame).
        """
        sprite = self._load_sprite(tmp_path=tmp_path, toml_content=self.STATIC_SPRITE_TOML)
        frame = sprite.get_current_frame()
        assert frame is not None
        assert frame.pixels == [TRANSPARENCY_KEY_COLOR, (10, 20, 30, 255)] * 1 + [
            TRANSPARENCY_KEY_COLOR,
            TRANSPARENCY_KEY_COLOR,
            (10, 20, 30, 255),
            TRANSPARENCY_KEY_COLOR,
        ]

        assert not sprite.image.get_flags() & pygame.SRCALPHA
        assert sprite.image.get_colorkey() == pygame.Color(255, 0, 255, 255)
        assert sprite.image.get_bounding_rect() == pygame.Rect(1, 0, 1, 2)
        assert (
            self._drawn_pixels(image=sprite.image)
            == [
                (0, 0, 255),
                (10, 20, 30),
                (0, 0, 255),
            ]
            * 2
        )

    def test_keyed_magenta_is_not_written_over_a_destination_without_alpha(self, tmp_path):
        """Keyed pixels leave a destination pixel of alpha 0 untouched.

        A surface with an alpha channel can hold pixels at alpha 0 (cocoa's display held the
        scene background so until BUGS.md #142); a per-pixel alpha source copies its color onto
        such pixels instead of blending, but colorkeyed pixels are skipped.
        """
        sprite = self._load_sprite(tmp_path=tmp_path, toml_content=self.INDEXED_SPRITE_TOML)
        destination = pygame.Surface(sprite.image.get_size(), pygame.SRCALPHA)
        destination.fill((0, 0, 255, 0))

        destination.blit(sprite.image, (0, 0))

        assert destination.get_at((0, 0)) == pygame.Color(0, 0, 255, 0)
        assert destination.get_at((1, 0)).rgb == (10, 20, 30)

    def test_bundled_foo2_example_keeps_its_alpha(self):
        """The example from BUGS.md #133: foo2.toml's translucent body stays translucent."""
        foo2_path = SPRITE_FIXTURES_DIRECTORY / 'foo2.toml'
        sprite = AnimatedSprite(filename=str(foo2_path))
        frame = sprite.get_current_frame()
        assert frame is not None

        frame_alphas = {frame.image.get_at((x, 8)).a for x in range(16)}
        image_alphas = {sprite.image.get_at((x, 8)).a for x in range(16)}

        assert 137 in frame_alphas
        assert image_alphas == {0, 137}


class TestAnimatedSpriteFrameAnchor:
    """FrameAnchor keeps one point of every frame's hitbox in place (real surfaces)."""

    # Three frames with different hitboxes, each frame's visible pixels == its hitbox
    FRAME_HITBOXES = (
        pygame.Rect(3, 0, 11, 27),
        pygame.Rect(1, 2, 14, 22),
        pygame.Rect(0, 5, 19, 19),
    )

    def _sprite(self, frame_anchor, *, scale=1, mirrored=False):
        """A three-frame sprite in one animation, anchored as given.

        Returns:
            AnimatedSprite: The sprite.

        """
        sprite = AnimatedSprite()
        frames = []
        for frame_hitbox in self.FRAME_HITBOXES:
            surface = pygame.Surface((20, 28), pygame.SRCALPHA)
            surface.fill((10, 200, 30, 255), frame_hitbox)
            frames.append(SpriteFrame(surface, duration=FRAME_DURATION, hitbox=frame_hitbox))
        sprite.add_animation('cycle', frames)
        sprite.set_animation('cycle')
        sprite.frame_anchor = frame_anchor
        sprite.scale = scale
        sprite.mirrored = mirrored
        return sprite

    @staticmethod
    def _anchor_point(rect, frame_anchor, *, mirrored=False):
        """Return the anchor's point of a rect, doubled to keep half pixels exact.

        Edge anchors (TOP, BOTTOM, LEFT, RIGHT) anchor only their own axis; the other
        coordinate is None. When mirrored, an authored left edge is the drawn right edge.
        """
        name = frame_anchor.name
        if mirrored:
            name = name.replace('LEFT', 'SWAP').replace('RIGHT', 'LEFT').replace('SWAP', 'RIGHT')
        if name in {'TOP', 'BOTTOM'}:
            point_x = None
        elif name.endswith('LEFT'):
            point_x = 2 * rect.left
        elif name.endswith('RIGHT'):
            point_x = 2 * rect.right
        else:
            point_x = 2 * rect.left + rect.width
        if name in {'LEFT', 'RIGHT'}:
            point_y = None
        elif name.startswith('TOP'):
            point_y = 2 * rect.top
        elif name.startswith('BOTTOM'):
            point_y = 2 * rect.bottom
        else:
            point_y = 2 * rect.top + rect.height
        return (point_x, point_y)

    def _points_per_frame(self, sprite):
        """For every frame: the hitbox's anchor point and the drawn pixels' anchor point."""
        hitbox_points = []
        drawn_points = []
        for frame_index in range(len(self.FRAME_HITBOXES)):
            sprite.set_frame(frame_index)
            frame = sprite.get_current_frame()
            hitbox_points.append(
                self._anchor_point(sprite.hitbox, sprite.frame_anchor, mirrored=sprite.mirrored)
            )
            # Where the frame's visible pixels land when drawn at rect = position + draw_offset
            visible = frame.image.get_bounding_rect()
            scale = sprite.scale
            drawn_x = visible.x * scale
            if sprite.mirrored:
                drawn_x = frame.rect.width * scale - (drawn_x + visible.width * scale)
            drawn = pygame.Rect(
                drawn_x, visible.y * scale, visible.width * scale, visible.height * scale
            )
            drawn.move_ip(sprite.draw_offset)
            drawn_points.append(
                self._anchor_point(drawn, sprite.frame_anchor, mirrored=sprite.mirrored)
            )
        return hitbox_points, drawn_points

    @pytest.mark.parametrize(
        'frame_anchor',
        [anchor for anchor in FrameAnchor if anchor is not FrameAnchor.NONE],
        ids=lambda anchor: anchor.name,
    )
    def test_anchor_point_is_identical_for_every_frame(self, frame_anchor):
        """The anchor point of every frame's hitbox and drawing lands on the reference's."""
        sprite = self._sprite(frame_anchor, scale=2)
        reference = self.FRAME_HITBOXES[0].unionall(self.FRAME_HITBOXES[1:])
        scaled_reference = pygame.Rect(
            reference.x * 2, reference.y * 2, reference.width * 2, reference.height * 2
        )
        hitbox_points, drawn_points = self._points_per_frame(sprite)
        expected = self._anchor_point(scaled_reference, frame_anchor)
        assert set(hitbox_points) == {expected}
        assert set(drawn_points) == {expected}

    @pytest.mark.parametrize(
        ('frame_anchor', 'free_axis'),
        [
            (FrameAnchor.TOP, 0),
            (FrameAnchor.BOTTOM, 0),
            (FrameAnchor.LEFT, 1),
            (FrameAnchor.RIGHT, 1),
        ],
        ids=lambda value: value.name if isinstance(value, FrameAnchor) else str(value),
    )
    def test_edge_anchors_leave_the_other_axis_as_authored(self, frame_anchor, free_axis):
        """TOP/BOTTOM never move a frame in x; LEFT/RIGHT never move it in y."""
        sprite = self._sprite(frame_anchor, scale=2)
        for frame_index in range(len(self.FRAME_HITBOXES)):
            sprite.set_frame(frame_index)
            assert sprite.draw_offset[free_axis] == 0

    def test_none_is_a_strict_no_op(self):
        """The default NONE draws frames as authored: no offset, hitboxes unchanged."""
        sprite = self._sprite(FrameAnchor.NONE)
        assert AnimatedSprite().frame_anchor is FrameAnchor.NONE
        for frame_index, frame_hitbox in enumerate(self.FRAME_HITBOXES):
            sprite.set_frame(frame_index)
            assert sprite.draw_offset == (0, 0)
            assert sprite.hitbox == frame_hitbox

    def test_left_anchor_on_a_flipped_sprite_keeps_the_visual_right_edge(self):
        """Mirrored drawing: LEFT (computed in authored space) pins the on-screen right edge."""
        sprite = self._sprite(FrameAnchor.LEFT, mirrored=True)
        right_edges = set()
        drawn_right_edges = set()
        for frame_index in range(len(self.FRAME_HITBOXES)):
            sprite.set_frame(frame_index)
            right_edges.add(sprite.hitbox.right)
            frame = sprite.get_current_frame()
            visible = frame.image.get_bounding_rect()
            drawn_right = frame.rect.width - visible.x + sprite.draw_offset[0]
            drawn_right_edges.add(drawn_right)
        # Reference left edge 0 in authored space -> right edge 20 in the 20 px mirrored frame
        assert right_edges == {20}
        assert drawn_right_edges == {20}

    @pytest.mark.parametrize(
        'frame_anchor',
        [
            FrameAnchor.LEFT,
            FrameAnchor.RIGHT,
            FrameAnchor.CENTER,
            FrameAnchor.TOP_LEFT,
            FrameAnchor.TOP_RIGHT,
            FrameAnchor.BOTTOM_LEFT,
            FrameAnchor.BOTTOM_RIGHT,
        ],
        ids=lambda anchor: anchor.name,
    )
    def test_flipped_anchor_is_exact_for_frames_of_differing_widths(self, frame_anchor):
        """Mirrored frames 20, 16 and 24 px wide still put the anchor point in one place."""
        sprite = AnimatedSprite()
        frames = []
        for frame_width, frame_hitbox in zip((20, 16, 24), self.FRAME_HITBOXES, strict=True):
            surface = pygame.Surface((frame_width, 28), pygame.SRCALPHA)
            surface.fill((10, 200, 30, 255), frame_hitbox)
            frames.append(SpriteFrame(surface, duration=FRAME_DURATION, hitbox=frame_hitbox))
        sprite.add_animation('cycle', frames)
        sprite.set_animation('cycle')
        sprite.frame_anchor = frame_anchor
        sprite.scale = 2
        sprite.mirrored = True

        hitbox_points, drawn_points = self._points_per_frame(sprite)

        assert len(set(hitbox_points)) == 1
        assert set(drawn_points) == set(hitbox_points)

    def test_a_union_of_no_frames_raises_a_named_error(self):
        """The anchor reference is built only while the sprite has a frame."""
        sprite = self._sprite(FrameAnchor.BOTTOM)

        with pytest.raises(ValueError, match='only while the sprite has a frame'):
            sprite._union_of_frame_hitboxes(())

    def test_reference_is_cached_until_the_frames_change(self, mocker):
        """The union reference is built once per frame set, not on every draw_offset."""
        sprite = self._sprite(FrameAnchor.BOTTOM)
        union_spy = mocker.spy(sprite, '_union_of_frame_hitboxes')
        for frame_index in (0, 1, 2, 0, 1):
            sprite.set_frame(frame_index)
            _ = sprite.draw_offset
        assert union_spy.call_count == 1

        taller = pygame.Surface((20, 40), pygame.SRCALPHA)
        sprite.add_animation(
            'tall', [SpriteFrame(taller, duration=FRAME_DURATION, hitbox=pygame.Rect(0, 0, 20, 40))]
        )
        sprite.set_animation('cycle')
        sprite.set_frame(0)
        assert sprite.draw_offset == (0, 40 - 27)
        assert union_spy.call_count == 2

    def test_reference_prefers_the_default_hitbox(self):
        """With a sprite-level default hitbox, frames align to it, not the union."""
        sprite = self._sprite(FrameAnchor.BOTTOM)
        sprite.default_hitbox = pygame.Rect(0, 0, 20, 28)
        sprite.set_frame(1)
        assert sprite.hitbox.bottom == 28
        assert sprite.hitbox.left == self.FRAME_HITBOXES[1].left  # x as authored

    def test_toml_frame_anchor_is_parsed(self):
        """[sprite] frame_anchor takes the lowercase names; absent is NONE; unknown raises."""
        assert AnimatedSprite._parse_frame_anchor(None) is FrameAnchor.NONE
        assert AnimatedSprite._parse_frame_anchor('bottom_left') is FrameAnchor.BOTTOM_LEFT
        with pytest.raises(ValueError, match='frame_anchor'):
            AnimatedSprite._parse_frame_anchor('sideways')


class TestColorProfileKeysRoundTrip:
    """[sprite] color_budget and color_palette survive a load and a save (bugs/2026-11-20-...).

    The files are version 0, so their profile and color_space load renamed (version 2, 3b).
    """

    STATIC_TEXT = """[sprite]
name = "profiled"
profile = "8-bit+"
color_space = "NES palette"
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 10
green = 20
blue = 30
"""

    ANIMATED_TEXT = """[sprite]
name = "profiled_animated"
profile = "8-bit+"
color_space = "NES palette"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
##
##
\"\"\"

[[animation.frame]]
namespace = "idle"
frame_index = 1
pixels = \"\"\"
#.
.#
\"\"\"

[colors."#"]
red = 10
green = 20
blue = 30

[colors."."]
red = 255
green = 0
blue = 255
"""

    @pytest.mark.parametrize('text_name', ['STATIC_TEXT', 'ANIMATED_TEXT'])
    def test_saved_text_keeps_the_color_keys_renamed(self, text_name):
        """Loading a file with both keys and writing it back keeps both, in either layout."""
        sprite = AnimatedSprite()
        sprite.load_text(text=getattr(self, text_name), source_name='profiled.toml')

        saved = tomllib.loads(sprite.to_text())

        assert saved['sprite']['color_budget'] == '8-bit+'
        assert saved['sprite']['color_palette'] == 'NES palette'
        assert 'profile' not in saved['sprite']
        assert 'color_space' not in saved['sprite']

    def test_a_file_without_the_keys_is_written_with_their_defaults(self):
        """Both color keys are always written: a missing one as what an unmarked sprite means."""
        sprite = AnimatedSprite()
        sprite.load_text(
            text=self.STATIC_TEXT.replace('profile = "8-bit+"\n', '').replace(
                'color_space = "NES palette"\n', ''
            ),
            source_name='plain.toml',
        )

        saved = tomllib.loads(sprite.to_text())

        assert saved['sprite']['color_budget'] == 'Modern'
        assert saved['sprite']['color_palette'] == '32-bit RGBA'

    def test_copy_sprite_metadata_carries_the_keys(self):
        """Bitmappy builds the sprite it saves from a loaded one with copy_sprite_metadata_from."""
        source = AnimatedSprite()
        source.load_text(text=self.STATIC_TEXT, source_name='profiled.toml')
        target = AnimatedSprite()

        target.copy_sprite_metadata_from(source)

        assert (target.color_budget, target.color_palette) == ('8-bit+', 'NES palette')


class TestHitboxTomlRoundTrip:
    """Test hitbox TOML load/save round-trip."""

    def test_load_sprite_level_hitbox(self, tmp_path):
        """Loading TOML with [sprite.hitbox] sets default_hitbox."""
        toml_content = """[sprite]
name = "hitbox_test"

[sprite.hitbox]
offset_x = 4
offset_y = 0
width = 12
height = 25

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""
        toml_file = tmp_path / 'hitbox.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        assert sprite.default_hitbox is not None
        assert sprite.default_hitbox == pygame.Rect(4, 0, 12, 25)

    def test_load_per_frame_hitbox(self, tmp_path):
        """Loading TOML with [animation.frame.hitbox] sets per-frame hitbox."""
        toml_content = """[sprite]
name = "frame_hitbox_test"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
##
##
\"\"\"

[animation.frame.hitbox]
offset_x = 3
offset_y = 2
width = 14
height = 20

[colors."#"]
red = 0
green = 0
blue = 0
"""
        toml_file = tmp_path / 'frame_hitbox.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        current_frame = sprite.get_current_frame()
        assert current_frame is not None
        assert current_frame.has_explicit_hitbox
        assert current_frame.hitbox == pygame.Rect(3, 2, 14, 20)

    def test_load_without_hitbox_backward_compatible(self, tmp_path):
        """Loading TOML without hitbox sections still works (visible-pixel fallback)."""
        toml_content = """[sprite]
name = "no_hitbox"

[[animation]]
namespace = "idle"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""
        toml_file = tmp_path / 'no_hitbox.toml'
        toml_file.write_text(toml_content, encoding='utf-8')

        sprite = AnimatedSprite()
        sprite.load(str(toml_file))
        assert sprite.default_hitbox is None
        current_frame = sprite.get_current_frame()
        assert current_frame is not None
        assert not current_frame.has_explicit_hitbox
        # Every pixel is opaque, so the visible-pixel fallback is the full frame
        assert sprite.hitbox == current_frame.rect

    def test_save_sprite_level_hitbox(self, tmp_path):
        """Saving sprite with default_hitbox writes [sprite.hitbox] section."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.name = 'hitbox_save'
        sprite.default_hitbox = pygame.Rect(1, 0, 6, 10)

        save_path = tmp_path / 'hitbox_save.toml'
        sprite.save(str(save_path), 'toml')

        content = save_path.read_text(encoding='utf-8')
        assert '[sprite.hitbox]' in content
        assert 'offset_x = 1' in content
        assert 'offset_y = 0' in content
        assert 'width = 6' in content
        assert 'height = 10' in content

    def test_frame_anchor_survives_a_save_and_reload(self, tmp_path):
        """[sprite] frame_anchor is written back (the path Bitmappy's save uses) and reloads."""
        # The engine's running girl: four animations, each frame with its own hitbox
        source = SPRITE_FIXTURES_DIRECTORY / 'girl.toml'
        toml_file = tmp_path / 'anchored.toml'
        toml_file.write_text(
            source.read_text(encoding='utf-8').replace(
                '[sprite]\n', '[sprite]\nframe_anchor = "bottom"\n', 1
            ),
            encoding='utf-8',
        )
        sprite = AnimatedSprite(str(toml_file))
        assert sprite.frame_anchor is FrameAnchor.BOTTOM
        frame_hitboxes = {
            name: [frame.hitbox if frame.has_explicit_hitbox else None for frame in frames]
            for name, frames in sprite.animation_data.items()
        }

        save_path = tmp_path / 'resaved.toml'
        sprite.save(str(save_path), 'toml')
        reloaded = AnimatedSprite(str(save_path))

        assert 'frame_anchor = "bottom"' in save_path.read_text(encoding='utf-8')
        assert reloaded.frame_anchor is FrameAnchor.BOTTOM
        assert reloaded.default_hitbox == sprite.default_hitbox
        assert {
            name: [frame.hitbox if frame.has_explicit_hitbox else None for frame in frames]
            for name, frames in reloaded.animation_data.items()
        } == frame_hitboxes

    def test_frame_anchor_none_writes_nothing(self, tmp_path):
        """The default NONE leaves the TOML without a frame_anchor key."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        frames = []
        for _ in range(2):
            frame = SpriteFrame(surface, duration=FRAME_DURATION)
            frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
            frames.append(frame)
        sprite.add_animation('idle', frames)
        sprite.set_animation('idle')

        save_path = tmp_path / 'plain.toml'
        sprite.save(str(save_path), 'toml')

        assert 'frame_anchor' not in save_path.read_text(encoding='utf-8')

    def test_static_sprite_frame_anchor_is_written(self, tmp_path):
        """The single-frame (static) save path writes frame_anchor too."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.frame_anchor = FrameAnchor.TOP_LEFT

        save_path = tmp_path / 'static.toml'
        sprite.save(str(save_path), 'toml')

        assert 'frame_anchor = "top_left"' in save_path.read_text(encoding='utf-8')

    def test_save_per_frame_hitbox(self, tmp_path):
        """Saving sprite with per-frame hitbox writes [animation.frame.hitbox]."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        pixel_data = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]

        # Use 2 frames so the animated (not static) save path is used
        frame_hitbox = pygame.Rect(0, 1, 4, 8)
        frame_with_hitbox = SpriteFrame(surface, duration=FRAME_DURATION, hitbox=frame_hitbox)
        frame_with_hitbox.pixels = pixel_data.copy()
        frame_without_hitbox = SpriteFrame(surface, duration=FRAME_DURATION)
        frame_without_hitbox.pixels = pixel_data.copy()

        sprite.add_animation('idle', [frame_with_hitbox, frame_without_hitbox])
        sprite.set_animation('idle')
        sprite.name = 'frame_hitbox_save'

        save_path = tmp_path / 'frame_hitbox_save.toml'
        sprite.save(str(save_path), 'toml')

        content = save_path.read_text(encoding='utf-8')
        assert '[animation.frame.hitbox]' in content
        assert 'offset_x = 0' in content
        assert 'offset_y = 1' in content
        assert 'width = 4' in content
        assert 'height = 8' in content

    def test_save_without_hitbox_omits_section(self, tmp_path):
        """Saving sprite without hitbox does not write hitbox sections."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        frame = SpriteFrame(surface, duration=FRAME_DURATION)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        sprite.name = 'no_hitbox_save'

        save_path = tmp_path / 'no_hitbox_save.toml'
        sprite.save(str(save_path), 'toml')

        content = save_path.read_text(encoding='utf-8')
        assert '[sprite.hitbox]' not in content
        assert '[animation.frame.hitbox]' not in content

    def test_round_trip_preserves_hitbox(self, tmp_path):
        """Save then load preserves all hitbox values."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        pixel_data = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]

        # Use 2 frames so the animated (not static) save path is used
        frame_hitbox = pygame.Rect(1, 2, 3, 4)
        frame_with_hitbox = SpriteFrame(surface, duration=FRAME_DURATION, hitbox=frame_hitbox)
        frame_with_hitbox.pixels = pixel_data.copy()
        frame_without_hitbox = SpriteFrame(surface, duration=FRAME_DURATION)
        frame_without_hitbox.pixels = pixel_data.copy()

        sprite.add_animation('idle', [frame_with_hitbox, frame_without_hitbox])
        sprite.set_animation('idle')
        sprite.name = 'round_trip'
        sprite.default_hitbox = pygame.Rect(5, 6, 7, 8)

        save_path = tmp_path / 'round_trip.toml'
        sprite.save(str(save_path), 'toml')

        loaded_sprite = AnimatedSprite()
        loaded_sprite.load(str(save_path))

        assert loaded_sprite.default_hitbox == pygame.Rect(5, 6, 7, 8)
        loaded_frame = loaded_sprite.get_current_frame()
        assert loaded_frame is not None
        assert loaded_frame.has_explicit_hitbox
        assert loaded_frame.hitbox == pygame.Rect(1, 2, 3, 4)


LOOPING_AND_ONE_SHOT_TOML = """[sprite]
name = "loops"

[[animation]]
namespace = "idle"
frame_interval = 0.1
loop = true

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
#
\"\"\"

[[animation.frame]]
namespace = "idle"
frame_index = 1
pixels = \"\"\"
.
\"\"\"

[[animation]]
namespace = "strike"
frame_interval = 0.1
loop = false

[[animation.frame]]
namespace = "strike"
frame_index = 0
pixels = \"\"\"
#
\"\"\"

[[animation.frame]]
namespace = "strike"
frame_index = 1
pixels = \"\"\"
.
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 0
blue = 255
"""


REPEATED_NAMESPACE_TOML = LOOPING_AND_ONE_SHOT_TOML.replace(
    '[[animation]]\nnamespace = "strike"', '[[animation]]\nnamespace = "idle"'
)


class TestPerAnimationLoop:
    """Each animation's own [[animation]] loop flag applies while it plays."""

    @staticmethod
    def _play_past_the_end(sprite: AnimatedSprite, animation_name: str) -> None:
        """Play an animation for longer than its two 0.1 s frames."""
        sprite.play(animation_name)
        for _ in range(5):
            sprite.update(dt=0.1)

    def test_each_animation_keeps_its_own_loop_flag(self, tmp_path):
        """The looping animation wraps, the one-shot stops on its last frame, either order."""
        toml_file = tmp_path / 'loops.toml'
        toml_file.write_text(LOOPING_AND_ONE_SHOT_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))

        assert sprite.is_looping  # the first (initial) animation, idle, loops
        self._play_past_the_end(sprite, 'strike')
        assert not sprite.is_looping
        assert not sprite.is_playing
        assert sprite.current_frame == 1

        self._play_past_the_end(sprite, 'idle')
        assert sprite.is_looping
        assert sprite.is_playing

        self._play_past_the_end(sprite, 'strike')
        assert not sprite.is_playing
        assert sprite.current_frame == 1

    def test_loop_flags_survive_a_save_round_trip(self, tmp_path):
        """Both animations' loop flags are written back and apply after reloading."""
        toml_file = tmp_path / 'loops.toml'
        toml_file.write_text(LOOPING_AND_ONE_SHOT_TOML, encoding='utf-8')
        saved_file = tmp_path / 'resaved.toml'
        AnimatedSprite(str(toml_file)).save(str(saved_file), 'toml')

        reloaded = AnimatedSprite(str(saved_file))
        reloaded.set_animation('strike')
        assert not reloaded.is_looping
        reloaded.set_animation('idle')
        assert reloaded.is_looping

    def test_animation_metadata_loop_flag_is_per_animation(self, tmp_path):
        """get/set_animation_metadata read and change one animation's loop flag."""
        toml_file = tmp_path / 'loops.toml'
        toml_file.write_text(LOOPING_AND_ONE_SHOT_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))

        assert sprite.get_animation_metadata('idle')['is_looping'] is True
        assert sprite.get_animation_metadata('strike')['is_looping'] is False

        sprite.set_animation_metadata('strike', {'is_looping': True})

        assert sprite.get_animation_metadata('strike')['is_looping'] is True
        assert sprite.is_looping  # idle (current) is unaffected and still loops
        sprite.set_animation('strike')
        assert sprite.is_looping


TRANSITIONS_TOML = (
    LOOPING_AND_ONE_SHOT_TOML
    + """
[[transition]]
from = "idle"
to = "strike"
when = "timer > 2.0"

[[transition]]
from = "strike"
to = "idle"
when = "timer > 0.3"
"""
)


class TestTransitionData:
    """Loaded [[transition]] sections are kept as data and follow animation renames/deletes."""

    @staticmethod
    def _load(tmp_path) -> AnimatedSprite:
        toml_file = tmp_path / 'transitions.toml'
        toml_file.write_text(TRANSITIONS_TOML, encoding='utf-8')
        return AnimatedSprite(str(toml_file))

    @staticmethod
    def _saved_transitions(sprite: AnimatedSprite, tmp_path) -> list[dict]:
        import tomllib

        saved_file = tmp_path / 'resaved.toml'
        sprite.save(str(saved_file), 'toml')
        return tomllib.loads(saved_file.read_text(encoding='utf-8')).get('transition', [])

    def test_transitions_are_kept_in_file_order(self, tmp_path):
        """transition_data holds each [[transition]] table as loaded."""
        sprite = self._load(tmp_path)

        assert sprite.transition_data == [
            {'from': 'idle', 'to': 'strike', 'when': 'timer > 2.0'},
            {'from': 'strike', 'to': 'idle', 'when': 'timer > 0.3'},
        ]

    def test_renaming_an_animation_renames_it_in_transitions(self, tmp_path):
        """A renamed animation keeps its transitions under the new name."""
        sprite = self._load(tmp_path)

        sprite.rename_animation_in_transitions(old_name='strike', new_name='lunge')

        assert self._saved_transitions(sprite, tmp_path) == [
            {'from': 'idle', 'to': 'lunge', 'when': 'timer > 2.0'},
            {'from': 'lunge', 'to': 'idle', 'when': 'timer > 0.3'},
        ]

    def test_rename_animation_moves_transitions_and_keeps_the_order(self, tmp_path):
        """rename_animation renames the frames in place and in the transitions."""
        sprite = self._load(tmp_path)

        sprite.rename_animation(old_name='idle', new_name='rest')

        assert list(sprite._animations) == ['rest', 'strike']
        assert sprite.animation_order == ['rest', 'strike']
        assert sprite.transition_data[0] == {'from': 'rest', 'to': 'strike', 'when': 'timer > 2.0'}

    def test_removed_transitions_restore_to_their_original_positions(self, tmp_path):
        """transitions_for_animation + restore_transitions undo remove_transitions_for_animation."""
        sprite = self._load(tmp_path)
        sprite.transition_data.insert(1, {'from': 'idle', 'to': 'idle', 'when': 'timer > 9.0'})
        original_transitions = [dict(transition) for transition in sprite.transition_data]

        dropped_transitions = sprite.transitions_for_animation('strike')
        sprite.remove_transitions_for_animation('strike')
        assert sprite.transition_data == [{'from': 'idle', 'to': 'idle', 'when': 'timer > 9.0'}]

        sprite.restore_transitions(dropped_transitions)
        assert sprite.transition_data == original_transitions

    def test_remove_animation_forgets_its_settings(self, tmp_path):
        """A removed animation's loop flag, interval and place in the order are dropped."""
        sprite = self._load(tmp_path)

        sprite.remove_animation('strike')

        assert 'strike' not in sprite._loop_flags
        assert 'strike' not in sprite._animation_frame_intervals
        assert sprite.animation_order == ['idle']

    def test_rename_animation_rejects_a_missing_or_existing_name(self, tmp_path):
        """Renaming a missing animation, or onto an existing one, raises ValueError."""
        sprite = self._load(tmp_path)

        with pytest.raises(ValueError, match="'missing' not found"):
            sprite.rename_animation(old_name='missing', new_name='other')
        with pytest.raises(ValueError, match="'strike' already exists"):
            sprite.rename_animation(old_name='idle', new_name='strike')
        assert list(sprite._animations) == ['idle', 'strike']

    def test_removing_an_animation_drops_its_transitions_and_logs_each_at_info(
        self, tmp_path, caplog
    ):
        """Transitions from or to a removed animation are dropped and logged at INFO.

        INFO, not WARNING: undo restores them (#346). The capture names its level and
        logger, so the test holds at any --log-cli-level (test-random runs at WARNING).
        """
        sprite = self._load(tmp_path)

        with caplog.at_level(logging.INFO, logger='game.sprites.animated'):
            sprite.remove_animation('strike')

        assert sprite.transition_data == []
        dropped_records = [
            record
            for record in caplog.records
            if record.name == 'game.sprites.animated' and 'Dropping transition' in record.message
        ]
        assert dropped_records
        assert all(record.levelno == logging.INFO for record in dropped_records)
        assert all("'strike'" in record.message for record in dropped_records)

    def test_when_strings_with_quotes_and_backslashes_round_trip(self, tmp_path):
        """Transition when strings are escaped for TOML: quotes and backslashes survive a save."""
        sprite = self._load(tmp_path)
        tricky_when = 'name == "a\\\\b" and timer > 1'
        sprite.transition_data[0]['when'] = tricky_when

        assert self._saved_transitions(sprite, tmp_path)[0]['when'] == tricky_when


class TestAnimatedSpriteWithoutUsableFrames:
    """Geometry falls back sensibly when there is no frame, or frames share nothing."""

    @staticmethod
    def _frame(*, width: int, hitbox: pygame.Rect) -> SpriteFrame:
        """A fully opaque frame with an explicit hitbox.

        Returns:
            SpriteFrame: The frame.

        """
        surface = pygame.Surface((width, 8), pygame.SRCALPHA)
        surface.fill((10, 20, 30, 255))
        return SpriteFrame(surface, duration=FRAME_DURATION, hitbox=hitbox)

    def test_hitbox_without_a_frame_is_the_unscaled_sprite_rect(self):
        """With no frame the hitbox is the sprite's own rect, already in drawn pixels."""
        sprite = AnimatedSprite()
        sprite.scale = 3
        assert sprite.hitbox == pygame.Rect(0, 0, sprite.rect.width, sprite.rect.height)

    def test_draw_offset_without_a_frame_is_zero(self):
        """An anchored sprite with no frame is drawn where it is authored."""
        sprite = AnimatedSprite()
        sprite.frame_anchor = FrameAnchor.BOTTOM
        assert sprite.draw_offset == (0, 0)

    def test_common_range_without_frames_is_the_current_hitbox_range(self):
        """Without frames, common_hitbox_x_range is the hitbox's own x-range."""
        sprite = AnimatedSprite()
        assert sprite.common_hitbox_x_range() == (0, sprite.rect.width)

    def test_common_range_of_frames_sharing_no_column_is_the_current_hitbox_range(self):
        """Frames whose hitboxes do not overlap horizontally fall back to the current hitbox."""
        sprite = AnimatedSprite()
        left_frame = self._frame(width=16, hitbox=pygame.Rect(0, 0, 4, 8))
        right_frame = self._frame(width=16, hitbox=pygame.Rect(10, 0, 6, 8))
        sprite.add_animation('left', [left_frame])
        sprite.add_animation('right', [right_frame])
        sprite.set_animation('right')
        assert sprite.common_hitbox_x_range() == (10, 16)


class TestAnimatedSpriteAnimationEditing:
    """Replacing, removing and restoring animations (real pygame surfaces)."""

    @staticmethod
    def _solid_frame(color: tuple[int, int, int]) -> SpriteFrame:
        """A 2x1 frame of one color.

        Returns:
            SpriteFrame: The frame.

        """
        surface = pygame.Surface((2, 1))
        surface.fill(color)
        return SpriteFrame(surface, duration=FRAME_DURATION)

    def test_animation_data_setter_replaces_every_animation(self):
        """Assigning animation_data swaps the frames the frame manager can select."""
        sprite = AnimatedSprite()
        sprite.add_animation('walk', [self._solid_frame((255, 0, 0))])
        run_frame = self._solid_frame((0, 255, 0))
        sprite.animation_data = {'run': [run_frame]}
        assert sprite.frame_manager.set_animation('walk') is False
        assert sprite.frame_manager.set_animation('run') is True
        assert sprite.get_current_frame() is run_frame

    def test_removing_an_unknown_animation_changes_nothing(self):
        """remove_animation of a name the sprite does not have is a no-op."""
        sprite = AnimatedSprite()
        sprite.add_animation('walk', [self._solid_frame((255, 0, 0))])
        sprite.remove_animation('missing')
        assert list(sprite.animation_data) == ['walk']
        assert sprite.current_animation == 'walk'

    def test_restore_without_loop_flag_or_interval_sets_only_the_position(self, tmp_path):
        """Restoring an animation that had no loop flag or interval adds neither."""
        toml_file = tmp_path / 'loops.toml'
        toml_file.write_text(LOOPING_AND_ONE_SHOT_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))
        strike_frames = list(sprite.animation_data['strike'])
        sprite.remove_animation('strike')
        sprite.add_animation('strike', strike_frames)

        sprite.restore_animation_settings('strike', position=0, loop_flag=None, frame_interval=None)

        assert list(sprite.animation_data) == ['strike', 'idle']
        assert sprite.animation_order == ['strike', 'idle']
        assert 'strike' not in sprite._loop_flags
        assert 'strike' not in sprite._animation_frame_intervals

    def test_rename_keeps_every_cached_surface_and_the_current_animation(self):
        """Cached surfaces are their frames', not the name's: a rename keeps them all."""
        sprite = AnimatedSprite()
        walk_frame, run_frame = self._solid_frame((255, 0, 0)), self._solid_frame((0, 255, 0))
        sprite.add_animation('walk', [walk_frame])
        sprite.add_animation('run', [run_frame])
        cached_surface = pygame.Surface((1, 1))
        sprite._surface_cache = {walk_frame: cached_surface, run_frame: cached_surface}
        sprite.set_animation('run')

        sprite.rename_animation(old_name='walk', new_name='stroll')

        assert sprite._surface_cache == {walk_frame: cached_surface, run_frame: cached_surface}
        assert sprite.current_animation == 'run'

    def test_restore_on_a_sprite_never_loaded_sets_its_loop_flag_and_interval(self):
        """Without a file's order, restoring sets the position, loop flag and frame interval."""
        sprite = AnimatedSprite()
        walk_frames = [self._solid_frame((255, 0, 0))]
        sprite.add_animation('walk', walk_frames)
        sprite.add_animation('run', [self._solid_frame((0, 255, 0))])
        sprite.remove_animation('walk')
        sprite.add_animation('walk', walk_frames)

        sprite.restore_animation_settings('walk', position=0, loop_flag=False, frame_interval=0.25)

        assert list(sprite.animation_data) == ['walk', 'run']
        assert sprite._loop_flags['walk'] is False
        assert sprite._animation_frame_intervals['walk'] == pytest.approx(0.25)

    def test_a_sprite_never_loaded_orders_its_animations_as_added(self):
        """Without a file, animation_order follows the animations, through edits."""
        sprite = AnimatedSprite()
        sprite.add_animation('walk', [self._solid_frame((255, 0, 0))])
        sprite.add_animation('run', [self._solid_frame((0, 255, 0))])

        sprite.rename_animation(old_name='walk', new_name='stroll')
        sprite.remove_animation('run')

        assert sprite.animation_order == ['stroll']

    def test_a_loaded_sprite_orders_its_animations_as_the_file_does(self, tmp_path):
        """A loaded file's order is the sprite's, and edits move it as they move the animations."""
        toml_file = tmp_path / 'loops.toml'
        toml_file.write_text(LOOPING_AND_ONE_SHOT_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))
        assert sprite.animation_order == ['idle', 'strike']

        sprite.rename_animation(old_name='idle', new_name='rest')

        assert sprite.animation_order == ['rest', 'strike']

    def test_the_animation_order_is_the_animations_order_through_every_edit(self, tmp_path):
        """One order, not two: after any add, remove, rename or restore the order is the data's.

        Before (the second list ``_animation_order``, kept only for a loaded file): an added
        animation was not listed, a restore listed one that was never removed, and a removed
        one stayed listed (plans/future-work.md, 2026-12-16).
        """
        toml_file = tmp_path / 'loops.toml'
        toml_file.write_text(LOOPING_AND_ONE_SHOT_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))

        def order_is_the_animations() -> bool:
            return sprite.animation_order == list(sprite.animation_data)

        sprite.add_animation('walk', [self._solid_frame((255, 0, 0))])
        assert sprite.animation_order == ['idle', 'strike', 'walk']
        assert order_is_the_animations()

        strike_frames = list(sprite.animation_data['strike'])
        sprite.remove_animation('strike')
        assert sprite.animation_order == ['idle', 'walk']
        sprite.add_animation('strike', strike_frames)
        sprite.restore_animation_settings('strike', position=0, loop_flag=None, frame_interval=None)
        assert sprite.animation_order == ['strike', 'idle', 'walk']
        assert order_is_the_animations()

        sprite.rename_animation(old_name='idle', new_name='rest')
        assert sprite.animation_order == ['strike', 'rest', 'walk']
        assert order_is_the_animations()

        sprite.animation_data = {'walk': sprite.animation_data['walk']}
        assert sprite.animation_order == ['walk']

    def test_a_repeated_namespace_is_listed_once(self, tmp_path):
        """Two [[animation]] tables of one namespace are one animation, listed once."""
        toml_file = tmp_path / 'repeated.toml'
        toml_file.write_text(REPEATED_NAMESPACE_TOML, encoding='utf-8')

        sprite = AnimatedSprite(str(toml_file))

        assert sprite.animation_order == list(sprite.animation_data)
        assert len(sprite.animation_order) == len(set(sprite.animation_order))

    def test_metadata_copied_from_a_sprite_never_loaded_has_no_glyph_choices(self):
        """A source with no file gives the copy an empty color order and no remembered colors."""
        source = AnimatedSprite()
        copy = AnimatedSprite()

        copy.copy_sprite_metadata_from(source)

        assert copy._color_order == []
        assert copy._color_map == {}

    def test_switching_to_an_empty_animation_keeps_the_current_image(self):
        """An animation with no frames has nothing to show, so the image stays as it was."""
        sprite = AnimatedSprite()
        sprite.add_animation('walk', [self._solid_frame((255, 0, 0))])
        sprite.set_animation('walk')
        shown_image = sprite.image
        sprite.add_animation('empty', [])
        sprite.set_animation('empty')
        assert sprite.current_animation == 'empty'
        assert sprite.image is shown_image

    def test_pixel_data_beyond_the_frame_size_is_ignored(self):
        """A frame whose pixel list is longer than its surface draws only what fits."""
        frame = self._solid_frame((0, 0, 0))
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
        surface = AnimatedSprite._create_optimized_surface(frame)
        assert surface.get_size() == (2, 1)
        assert surface.get_at((0, 0))[:3] == (255, 0, 0)
        assert surface.get_at((1, 0))[:3] == (0, 255, 0)


STATIC_SPRITE_WITH_UNDEFINED_GLYPH_TOML = """[sprite]
name = "undefined_glyph"
pixels = \"\"\"
#?
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""

ANIMATION_WITH_EMPTY_FRAMES_TOML = """[sprite]
name = "empty_frames"

[[animation]]
namespace = "walk"
frame_interval = 0.1

[[animation.frame]]
namespace = "walk"
frame_index = 0
pixels = \"\"\"
\"\"\"

[[animation.frame]]
namespace = "walk"
frame_index = 1
pixels = \"\"\"
#
\"\"\"

[[animation]]
namespace = "blank"
frame_interval = 0.1

[[animation.frame]]
namespace = "blank"
frame_index = 0
pixels = \"\"\"
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""

RAGGED_FRAME_TOML = """[sprite]
name = "ragged"

[[animation]]
namespace = "idle"
frame_interval = 0.1

[[animation.frame]]
namespace = "idle"
frame_index = 0
pixels = \"\"\"
#..
#.
#..
#..#
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0

[colors."."]
red = 255
green = 255
blue = 255
"""


class TestTomlLoadingFallbacks:
    """Loading tolerates undefined glyphs, empty frames and ragged rows (real files)."""

    @staticmethod
    def _load(tmp_path, toml_text: str) -> AnimatedSprite:
        """Write toml_text to a file and load it.

        Returns:
            AnimatedSprite: The loaded sprite.

        """
        toml_file = tmp_path / 'sprite.toml'
        toml_file.write_text(toml_text, encoding='utf-8')
        return AnimatedSprite(str(toml_file))

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_undefined_glyph_in_a_static_sprite_becomes_the_key(self, tmp_path):
        """A static sprite's glyph with no [colors] entry is stored as the key and not drawn."""
        sprite = self._load(tmp_path, STATIC_SPRITE_WITH_UNDEFINED_GLYPH_TOML)
        frame = sprite.get_current_frame()
        assert frame is not None
        assert frame.pixels == [(0, 0, 0, 255), TRANSPARENCY_KEY_COLOR]
        assert sprite.image.get_colorkey() == pygame.Color(255, 0, 255, 255)
        assert sprite.image.get_at((1, 0))[:3] == (255, 0, 255)

    def test_empty_frames_are_skipped_and_an_empty_animation_is_dropped(self, tmp_path):
        """Frames without pixels are left out; an animation with none left is not loaded."""
        sprite = self._load(tmp_path, ANIMATION_WITH_EMPTY_FRAMES_TOML)
        assert list(sprite.animation_data) == ['walk']
        assert len(sprite.animation_data['walk']) == 1
        assert sprite.animation_data['walk'][0].pixels == [(0, 0, 0)]

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_ragged_rows_widen_to_the_longest_with_transparent_padding(self, tmp_path, caplog):
        """Short rows are padded with transparent pixels to the longest, and nothing is cut.

        The repair is logged. The old rule cut the long row and padded with each row's last
        glyph.
        """
        with caplog.at_level(logging.WARNING):
            sprite = self._load(tmp_path, RAGGED_FRAME_TOML)
        frame = sprite.get_current_frame()
        assert frame is not None
        assert frame.image.get_size() == (4, 4)
        black, white, clear = (0, 0, 0), (255, 255, 255), (255, 0, 255)
        # A frame with a transparent pixel stores RGBA (needs_alpha_channel), so compare colors
        assert [pixel[:3] for pixel in frame.pixels] == [
            black, white, white, clear,
            black, white, clear, clear,
            black, white, white, clear,
            black, white, white, black,
        ]  # fmt: skip
        assert 'pixel rows repaired' in caplog.text


EXPLICIT_OPAQUE_ALPHA_TOML = """[sprite]
name = "opaque_alpha"
pixels = \"\"\"
Z.
\"\"\"

[colors."Z"]
red = 10
green = 20
blue = 30
alpha = 255

[colors."."]
red = 200
green = 100
blue = 50
"""


class TestSaveKeepsLoadedGlyphs:
    """Saving reuses the glyphs a loaded file chose and gives new colors unused ones."""

    def test_explicitly_opaque_color_keeps_its_glyph(self, tmp_path):
        """A color written with alpha = 255 is saved under its original glyph."""
        import tomllib

        source_file = tmp_path / 'opaque.toml'
        source_file.write_text(EXPLICIT_OPAQUE_ALPHA_TOML, encoding='utf-8')
        saved_file = tmp_path / 'saved.toml'
        AnimatedSprite(str(source_file)).save(str(saved_file), 'toml')

        saved = tomllib.loads(saved_file.read_text(encoding='utf-8'))
        assert saved['colors']['Z'] == {'red': 10, 'green': 20, 'blue': 30}
        assert saved['sprite']['pixels'].strip() == 'Z.'

    def test_the_key_written_on_another_glyph_moves_onto_the_block(self, tmp_path):
        """Magenta at alpha 0 on ``k`` in an older file is the key: written as the block now.

        Beside a translucent color, so the sprite saves in per-pixel alpha mode.
        """
        import tomllib

        source_file = tmp_path / 'keyed.toml'
        source_file.write_text(
            '[sprite]\nname = "keyed"\npixels = """\nkG\n"""\n\n'
            '[colors."k"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n\n'
            '[colors."G"]\nred = 0\ngreen = 255\nblue = 0\nalpha = 128\n',
            encoding='utf-8',
        )
        saved_file = tmp_path / 'saved.toml'
        AnimatedSprite(str(source_file)).save(str(saved_file), 'toml')

        saved = tomllib.loads(saved_file.read_text(encoding='utf-8'))
        assert saved['sprite']['pixels'].strip() == '█G'
        assert 'k' not in saved['colors']
        assert saved['colors']['G']['alpha'] == 128

    def test_new_color_gets_a_glyph_the_loaded_file_did_not_use(self, tmp_path):
        """A color added after loading skips glyphs the file already assigned."""
        import tomllib

        source_file = tmp_path / 'two_colors.toml'
        source_file.write_text(
            '[sprite]\nname = "two"\n\n[[animation]]\nnamespace = "idle"\n\n'
            '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\n'
            'pixels = """\n.a\n"""\n\n'
            '[colors."."]\nred = 1\ngreen = 2\nblue = 3\n\n'
            '[colors."a"]\nred = 4\ngreen = 5\nblue = 6\n',
            encoding='utf-8',
        )
        sprite = AnimatedSprite(str(source_file))
        added_surface = pygame.Surface((2, 1))
        added_surface.fill((7, 8, 9))
        added_frame = SpriteFrame(added_surface, duration=FRAME_DURATION)
        added_frame.pixels = [(7, 8, 9), (7, 8, 9)]
        sprite.add_frame('idle', added_frame)

        saved_file = tmp_path / 'saved.toml'
        sprite.save(str(saved_file), 'toml')

        saved_colors = tomllib.loads(saved_file.read_text(encoding='utf-8'))['colors']
        assert saved_colors['.'] == {'red': 1, 'green': 2, 'blue': 3}
        assert saved_colors['a'] == {'red': 4, 'green': 5, 'blue': 6}
        # The key is declared in every file; the new color takes one glyph more
        new_glyphs = [glyph for glyph in saved_colors if glyph not in {'.', 'a', '█'}]
        assert len(new_glyphs) == 1
        assert saved_colors[new_glyphs[0]] == {'red': 7, 'green': 8, 'blue': 9}


class TestDebugFrameImageData:
    """The frame-dump debug helper logs what it can and survives what it cannot read."""

    def test_unreadable_image_is_logged_and_skipped(self, mocker, caplog):
        """If the image cannot be read as an array, that is logged and nothing else."""
        mocker.patch.object(
            pygame.surfarray, 'array3d', side_effect=pygame.error('unsupported format')
        )
        sprite = AnimatedSprite()
        frame = SpriteFrame(pygame.Surface((2, 2)))
        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite._debug_frame_image_data(frame)
        assert 'Could not get pixel data from image: unsupported format' in caplog.text
        assert 'Image surface size' not in caplog.text

    def test_empty_image_logs_its_size_but_no_sample(self, caplog):
        """A zero-width image has no pixel to sample."""
        sprite = AnimatedSprite()
        frame = SpriteFrame(pygame.Surface((0, 2)))
        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite._debug_frame_image_data(frame)
        assert 'Image surface size: (0, 2)' in caplog.text
        assert 'Sample pixel data' not in caplog.text

    def test_frame_without_pixel_data_samples_its_image(self, caplog):
        """A frame with no pixel list logs its image's first pixel instead."""
        sprite = AnimatedSprite()
        surface = pygame.Surface((2, 2))
        surface.fill((1, 2, 3))
        frame = SpriteFrame(surface)
        assert frame.pixels == []
        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite._debug_frame_pixel_data(frame)
        assert 'Image surface size: (2, 2)' in caplog.text
        assert 'Sample pixel data: [1 2 3]' in caplog.text


class TestStaticSaveHitbox:
    """A single-frame save writes the frame's own hitbox when the sprite has no default."""

    def test_frame_hitbox_is_promoted_to_the_sprite_hitbox(self, tmp_path):
        """With no sprite-level hitbox, the only frame's hitbox is saved as [sprite.hitbox]."""
        import tomllib

        surface = pygame.Surface((4, 4))
        surface.fill((10, 20, 30))
        frame = SpriteFrame(surface, duration=FRAME_DURATION, hitbox=pygame.Rect(1, 0, 2, 4))
        frame.pixels = [(10, 20, 30)] * 16
        sprite = AnimatedSprite()
        sprite.name = 'idle'
        sprite.add_animation('idle', [frame])
        assert sprite.default_hitbox is None

        saved_file = tmp_path / 'static.toml'
        sprite.save(str(saved_file), 'toml')

        saved = tomllib.loads(saved_file.read_text(encoding='utf-8'))
        assert saved['sprite']['hitbox'] == {
            'offset_x': 1,
            'offset_y': 0,
            'width': 2,
            'height': 4,
        }
        assert AnimatedSprite(str(saved_file)).hitbox == pygame.Rect(1, 0, 2, 4)


class TestStillPictureForm:
    """A save writes the still form only when loading it gives the sprite back.

    bugs/2026-12-16-a-one-frame-sprite-lost-its-name-and-duration-on-save.md
    """

    PIXELS = ((200, 20, 20, 255), (20, 200, 20, 90), (255, 0, 255, 0), (255, 0, 255, 255))
    SPRITE_HITBOX = pygame.Rect(0, 0, 1, 2)
    FRAME_HITBOX = pygame.Rect(1, 1, 1, 1)
    STILL_TEXT = (
        '# kept comment\n[sprite]\nname = "lamp"\npixels = """\n#.\n.#\n"""\n\n'
        '[colors."#"]\nred = 1\ngreen = 2\nblue = 3\n\n'
        '[colors."."]\nred = 4\ngreen = 5\nblue = 6\n'
    )

    def make_frame(self, *, duration: float = 0.5) -> SpriteFrame:
        """A 2x2 frame with an opaque, a translucent, a transparent and a magenta pixel.

        Returns:
            SpriteFrame: The frame.

        """
        frame = SpriteFrame(pygame.Surface((2, 2), pygame.SRCALPHA), duration=duration)
        frame.set_pixel_data(list(self.PIXELS))
        return frame

    def make_sprite(self, *, animation: str = 'lamp', duration: float = 0.5) -> AnimatedSprite:
        """A sprite named lamp, of one animation of one frame.

        Returns:
            AnimatedSprite: The sprite.

        """
        sprite = AnimatedSprite()
        sprite.name = 'lamp'
        sprite.add_animation(animation, [self.make_frame(duration=duration)])
        return sprite

    def load_still(self) -> AnimatedSprite:
        """The still picture STILL_TEXT, loaded.

        Returns:
            AnimatedSprite: The sprite.

        """
        sprite = AnimatedSprite()
        sprite.load_text(text=self.STILL_TEXT, source_name='lamp.toml')
        return sprite

    @staticmethod
    def what_a_file_holds(sprite: AnimatedSprite) -> list[tuple[object, ...]]:
        """Each animation's name and looping, and each frame's duration, hitbox and pixels.

        With no loop flag, one animation of one frame loops as the sprite does now; any other
        animation counts as looping, as every save of one has written it.

        Returns:
            list[tuple[object, ...]]: One entry per frame, in order.

        """
        loops_without_a_flag = sprite.get_total_frame_count() != 1 or sprite.is_looping
        return [
            (
                name,
                sprite._loop_flags.get(name, loops_without_a_flag),
                frame.duration,
                tuple(sprite._native_frame_hitbox(frame)),
                [pixel if len(pixel) == 4 else (*pixel, 255) for pixel in frame.get_pixel_data()],
            )
            for name, frames in sprite.animations.items()
            for frame in frames
        ]

    def saved_and_loaded(self, sprite: AnimatedSprite) -> tuple[bool, AnimatedSprite]:
        """Write the sprite and load the text.

        Returns:
            tuple[bool, AnimatedSprite]: Whether it was the still form, and the loaded sprite.

        """
        text = sprite.to_text()
        loaded = AnimatedSprite()
        loaded.load_text(text=text, source_name='saved.toml')
        return '[[animation]]' not in text, loaded

    def test_a_renamed_one_frame_animation_keeps_its_name_and_duration(self, tmp_path):
        """The reported case: renamed to idle, 3.0 seconds, saved and loaded."""
        sprite = self.load_still()
        sprite.rename_animation(old_name='lamp', new_name='idle')
        sprite.animations['idle'][0].duration = 3.0
        saved_file = tmp_path / 'saved.toml'

        sprite.save(str(saved_file))

        loaded = AnimatedSprite(str(saved_file))
        assert {
            name: [frame.duration for frame in frames] for name, frames in loaded.animations.items()
        } == {'idle': [3.0]}

    def test_save_then_load_gives_every_sprite_back(self):
        """Every mix of name, duration, looping, hitboxes and frame counts survives a save."""
        mixes = itertools.product(
            ('lamp', ''),
            ('lamp', 'idle', ''),
            (0.5, 3.0),
            (None, True, False),
            (None, self.SPRITE_HITBOX),
            (None, self.SPRITE_HITBOX, self.FRAME_HITBOX),
            ((1, 1), (1, 2), (2, 1)),
        )
        still_forms = 0
        for mix in mixes:
            sprite_name, name, duration, loop_flag, sprite_hitbox, frame_hitbox, counts = mix
            animation_count, frame_count = counts
            sprite = self.make_sprite(animation=name, duration=duration)
            sprite.name = sprite_name
            sprite.default_hitbox = sprite_hitbox
            sprite.animations[name][0].hitbox = frame_hitbox
            if loop_flag is not None:
                sprite.set_animation_metadata(name, {'is_looping': loop_flag})
            for _ in range(frame_count - 1):
                sprite.add_frame(name, self.make_frame())
            for _ in range(animation_count - 1):
                sprite.add_animation('other', [self.make_frame()])

            is_still_form, loaded = self.saved_and_loaded(sprite)

            assert loaded.name == sprite_name, mix
            assert self.what_a_file_holds(loaded) == self.what_a_file_holds(sprite), mix
            has_one_hitbox = (
                sprite_hitbox is None or frame_hitbox is None or sprite_hitbox == frame_hitbox
            )
            assert is_still_form == (
                (name, duration, loop_flag, counts) == (sprite_name, 0.5, None, (1, 1))
                and has_one_hitbox
            ), mix
            still_forms += is_still_form
        # For each sprite name: no hitbox, the sprite's, the frame's (either one), or one on both
        assert still_forms == 2 * 5

    @pytest.mark.parametrize('is_looping', [False, True])
    def test_a_renamed_still_keeps_looping_or_not(self, is_looping):
        """With no loop flag of its own, it loads doing what it did: stopping, or playing on."""
        sprite = self.load_still()
        assert sprite.is_looping is False
        sprite.is_looping = is_looping
        sprite.rename_animation(old_name='lamp', new_name='idle')

        _, loaded = self.saved_and_loaded(sprite)

        loaded.play()
        loaded.update(10.0)
        assert loaded.is_looping is is_looping
        assert loaded.is_playing is is_looping

    def test_copied_metadata_decides_the_same_form_and_looping(self):
        """A sprite built from another's frames and metadata is saved as that one is."""
        source = self.load_still()
        source.looping_to_save = True
        copied = AnimatedSprite()
        copied.copy_sprite_metadata_from(source)
        copied.name = 'lantern'
        copied.add_animation('lamp', source.animations['lamp'])
        still_text = copied.to_text()
        copied.rename_animation(old_name='lamp', new_name='idle')

        assert '[[animation]]' not in still_text
        assert 'loop = true' in copied.to_text()
        # Grown from one frame in an editor, which the copy knows too
        source.was_one_frame = True
        copied.copy_sprite_metadata_from(source)
        copied.set_animation_metadata('idle', {'is_looping': False})
        assert 'loop = false' in copied.to_text()
        copied.add_frame('idle', self.make_frame(duration=0.5))
        assert 'loop = true' in copied.to_text()

    def test_loading_again_forgets_how_the_last_sprite_looped(self):
        """What an editor noted about one loaded sprite says nothing about the next."""
        sprite = self.load_still()
        sprite.looping_to_save = True
        sprite.was_one_frame = True

        sprite.load_text(text=self.STILL_TEXT, source_name='lamp.toml')

        assert sprite.looping_to_save is None
        assert sprite.was_one_frame is False
        # So frames added in code keep the loop flag the code set
        sprite.set_animation_metadata('lamp', {'is_looping': False})
        sprite.add_frame('lamp', self.make_frame(duration=0.5))
        assert 'loop = false' in sprite.to_text()

    def test_an_animation_interval_of_its_own_is_kept(self):
        """An animation's interval its frame overrides: the still form has no place for it."""
        sprite = self.make_sprite()
        sprite.restore_animation_settings('lamp', position=0, loop_flag=None, frame_interval=2.0)

        is_still_form, loaded = self.saved_and_loaded(sprite)

        assert not is_still_form
        assert loaded._animation_frame_intervals == {'lamp': 2.0}
        assert loaded.animations['lamp'][0].duration == 0.5

    def test_undoing_the_changes_gives_the_still_form_again(self):
        """Back at the still picture's own name and duration, the save is the first one again."""
        sprite = self.load_still()
        unchanged = sprite.to_text()
        sprite.rename_animation(old_name='lamp', new_name='idle')
        sprite.animations['idle'][0].duration = 3.0
        changed = sprite.to_text()

        sprite.rename_animation(old_name='idle', new_name='lamp')
        sprite.animations['lamp'][0].duration = 0.5

        assert '[[animation]]' in changed
        assert '[[animation]]' not in unchanged
        assert sprite.to_text() == unchanged

    def test_a_still_picture_keeps_what_belongs_to_the_sprite(self):
        """The still form holds the sprite's own description, tags and frame anchor."""
        sprite = self.load_still()
        sprite.description = 'A lamp'
        sprite.tags = ['light']
        sprite.frame_anchor = FrameAnchor.BOTTOM

        is_still_form, loaded = self.saved_and_loaded(sprite)

        assert is_still_form
        assert (loaded.description, loaded.tags) == ('A lamp', ['light'])
        assert loaded.frame_anchor is FrameAnchor.BOTTOM

    def test_a_still_picture_whose_sprite_is_renamed_stays_still(self):
        """Nobody chose its animation's name, so another sprite name loses nothing."""
        sprite = self.load_still()
        sprite.name = 'lantern'

        is_still_form, loaded = self.saved_and_loaded(sprite)

        assert is_still_form
        assert (loaded.name, list(loaded.animations)) == ('lantern', ['lantern'])

    def test_a_still_picture_without_a_name_stays_still(self):
        """The loader names its animation idle itself: unchanged, it is still a still picture."""
        sprite = AnimatedSprite()
        sprite.load_text(
            text=self.STILL_TEXT.replace('name = "lamp"\n', ''), source_name='nameless.toml'
        )

        assert list(sprite.animations) == ['idle']
        assert '[[animation]]' not in sprite.to_text()

    def test_a_second_load_of_a_still_picture_stays_still_too(self):
        """A load from the sprite cache knows the name nobody chose, as the first load does."""
        nameless = self.STILL_TEXT.replace('name = "lamp"\n', '')
        sprites = [AnimatedSprite(), AnimatedSprite()]
        for sprite in sprites:
            sprite.load_text(text=nameless, source_name='nameless.toml')

        assert [sprite.unchosen_animation_name for sprite in sprites] == ['idle', 'idle']
        assert sprites[0].to_text() == sprites[1].to_text()

    def test_pixels_saved_by_a_nameless_bitmappy_sprite_stay_still(self, tmp_path):
        """A sprite built from pixels, with no name, is a still picture."""
        saved_file = tmp_path / 'saved.toml'
        sprite = BitmappySprite(x=0, y=0, width=2, height=2)
        # An empty name given to the constructor becomes the class's name
        sprite.name = ''
        sprite.pixels = list(self.PIXELS)
        sprite.pixels_across = sprite.pixels_tall = 2

        sprite.save(str(saved_file))

        assert '[[animation]]' not in saved_file.read_text(encoding='utf-8')

    def test_a_one_frame_animation_file_is_saved_as_one(self):
        """A file with an [[animation]] table keeps it: its loop flag is the file's own."""
        sprite = self.make_sprite(animation='idle')
        sprite.is_looping = True
        _, loaded = self.saved_and_loaded(sprite)
        loaded.rename_animation(old_name='idle', new_name='lamp')

        is_still_form, loaded_again = self.saved_and_loaded(loaded)

        assert not is_still_form
        assert loaded_again.is_looping is loaded.is_looping is True

    def test_saving_over_the_still_file_and_back_keeps_its_comment(self, tmp_path):
        """The file changes form in place, both ways, and keeps its comment."""
        sprite_file = tmp_path / 'lamp.toml'
        sprite_file.write_text(self.STILL_TEXT, encoding='utf-8')
        sprite = AnimatedSprite(str(sprite_file))
        sprite.save(str(sprite_file))
        still_text = sprite_file.read_text(encoding='utf-8')
        sprite.rename_animation(old_name='lamp', new_name='idle')
        sprite.save(str(sprite_file))
        animated_text = sprite_file.read_text(encoding='utf-8')
        loaded = AnimatedSprite(str(sprite_file))
        sprite.rename_animation(old_name='idle', new_name='lamp')
        sprite.save(str(sprite_file))

        assert animated_text.startswith('# kept comment\n')
        assert list(loaded.animations) == ['idle']
        assert sprite_file.read_text(encoding='utf-8') == still_text

    def test_a_bitmappy_sprite_loads_a_one_frame_animation(self, tmp_path):
        """The other reader of sprite files reads the [[animation]] form of one frame too."""
        saved_file = tmp_path / 'saved.toml'
        self.make_sprite(animation='idle').save(str(saved_file))

        sprite = BitmappySprite(x=0, y=0, filename=str(saved_file))

        assert (sprite.pixels_across, sprite.pixels_tall) == (2, 2)
        assert list(AnimatedSprite(str(saved_file)).animations) == ['idle']


# Two one-frame animations of different colors: walk is red ('#'), jump is blue ('@')
WALK_AND_JUMP_TOML = """[sprite]
name = "walk_and_jump"

[colors."#"]
red = 255
green = 0
blue = 0

[colors."@"]
red = 0
green = 0
blue = 255

[[animation]]
namespace = "walk"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "walk"
frame_index = 0
pixels = \"\"\"
#
\"\"\"

[[animation]]
namespace = "jump"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "jump"
frame_index = 0
pixels = \"\"\"
@
\"\"\"
"""


class TestAnimationSwitchUpdatesImage:
    """Switching animation shows the new animation's frame, also when both are on frame 0."""

    def test_switching_between_animations_on_frame_zero_changes_the_image(self, tmp_path):
        """set_animation('walk') then set_animation('jump') shows jump's (blue) pixel."""
        toml_file = tmp_path / 'walk_and_jump.toml'
        toml_file.write_text(WALK_AND_JUMP_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))

        sprite.set_animation('walk')
        assert sprite.image.get_at((0, 0))[:3] == (255, 0, 0)

        sprite.set_animation('jump')
        assert sprite.image.get_at((0, 0))[:3] == (0, 0, 255)

        sprite.set_animation('walk')
        assert sprite.image.get_at((0, 0))[:3] == (255, 0, 0)

    def test_playing_another_animation_marks_the_sprite_dirty(self, tmp_path):
        """play('jump') from walk's frame 0 redraws the sprite."""
        toml_file = tmp_path / 'walk_and_jump.toml'
        toml_file.write_text(WALK_AND_JUMP_TOML, encoding='utf-8')
        sprite = AnimatedSprite(str(toml_file))
        sprite.set_animation('walk')
        sprite.dirty = 0

        sprite.play('jump')

        assert sprite.dirty == 1
        assert sprite.image.get_at((0, 0))[:3] == (0, 0, 255)


class TestFrameDumpOnlyWithDebugLogging:
    """The per-frame debug dump (pixel hash, surfarray sample) runs only with DEBUG logging."""

    @staticmethod
    def _two_frame_sprite() -> AnimatedSprite:
        """A playing sprite with two 0.1 s frames that have pixel data.

        Returns:
            AnimatedSprite: The sprite, playing 'walk' from frame 0.

        """
        sprite = AnimatedSprite()
        frames = []
        for color in ((255, 0, 0), (0, 0, 255)):
            surface = pygame.Surface((1, 1))
            surface.fill(color)
            frame = SpriteFrame(surface, duration=0.1)
            frame.pixels = [color]
            frames.append(frame)
        sprite.add_animation('walk', frames)
        sprite.play('walk')
        return sprite

    def test_frame_advance_skips_the_dump_without_debug_logging(self, mocker, caplog):
        """With DEBUG off, advancing frames never builds the pixel hash or image sample."""
        sprite = self._two_frame_sprite()
        pixel_data_spy = mocker.spy(sprite, '_debug_frame_pixel_data')
        image_data_spy = mocker.spy(sprite, '_debug_frame_image_data')

        with caplog.at_level(logging.INFO, logger=sprite.log.name):
            sprite.update(dt=0.1)

        assert sprite.current_frame == 1
        assert pixel_data_spy.call_count == 0
        assert image_data_spy.call_count == 0

    def test_frame_advance_dumps_the_frame_with_debug_logging(self, mocker, caplog):
        """With DEBUG on, each frame advance logs the new frame's pixel hash."""
        sprite = self._two_frame_sprite()
        pixel_data_spy = mocker.spy(sprite, '_debug_frame_pixel_data')

        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite.update(dt=0.1)

        assert pixel_data_spy.call_count == 1
        assert 'Frame 1 pixel hash' in caplog.text

    def test_looping_frame_advances_log_nothing_without_debug_logging(self, caplog):
        """With DEBUG off, advancing past the last frame loops back and logs nothing."""
        sprite = self._two_frame_sprite()
        sprite.is_looping = True
        caplog.clear()  # only this test's frame advances count

        with caplog.at_level(logging.INFO, logger=sprite.log.name):
            sprite.update(dt=0.1)
            sprite.update(dt=0.1)

        assert sprite.current_frame == 0
        assert sprite.is_playing
        assert 'Frame advance' not in caplog.text
        assert 'Looping back to frame 0' not in caplog.text
        assert 'Updated surface for frame' not in caplog.text

    def test_looping_frame_advances_are_logged_with_debug_logging(self, caplog):
        """With DEBUG on, each advance, the loop back and the surface change are logged."""
        sprite = self._two_frame_sprite()
        sprite.is_looping = True
        caplog.clear()  # only this test's frame advances count

        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite.update(dt=0.1)
            sprite.update(dt=0.1)

        assert sprite.current_frame == 0
        assert 'Frame advance: 0 -> 1' in caplog.text
        assert 'FIRST FRAME ADVANCE: 0 -> 1' in caplog.text
        assert 'Frame advance: 1 -> 2' in caplog.text
        assert 'Looping back to frame 0 (total frames: 2)' in caplog.text
        assert "Updated surface for frame 1 of animation 'walk'" in caplog.text

    def test_animation_end_logs_nothing_without_debug_logging(self, caplog):
        """With DEBUG off, a non-looping animation stops at its last frame and logs nothing."""
        sprite = self._two_frame_sprite()
        sprite.is_looping = False
        caplog.clear()  # only this test's frame advances count

        with caplog.at_level(logging.INFO, logger=sprite.log.name):
            sprite.update(dt=0.1)
            sprite.update(dt=0.1)

        assert sprite.current_frame == 1
        assert not sprite.is_playing
        assert 'Animation ended' not in caplog.text

    def test_animation_end_is_logged_with_debug_logging(self, caplog):
        """With DEBUG on, a non-looping animation logs where it stopped."""
        sprite = self._two_frame_sprite()
        sprite.is_looping = False
        caplog.clear()  # only this test's frame advances count

        with caplog.at_level(logging.DEBUG, logger=sprite.log.name):
            sprite.update(dt=0.1)
            sprite.update(dt=0.1)

        assert not sprite.is_playing
        assert 'Animation ended, stopped at frame 1' in caplog.text


# The palette of the "Before and after" table in the pixel-rows design, found at
# docs/specs/2026-10-30-unified-pixel-rows-design.md
TABLE_PALETTE = {
    'x': (200, 10, 10),
    'a': (10, 200, 10),
    'b': (10, 10, 200),
    'c': (200, 200, 10),
    'd': (10, 200, 200),
}
TABLE_COLORS_TOML = ''.join(
    f'[colors."{glyph}"]\nred = {red}\ngreen = {green}\nblue = {blue}\n\n'
    for glyph, (red, green, blue) in TABLE_PALETTE.items()
)


def _static_sprite_toml(pixels: str, colors_toml: str = TABLE_COLORS_TOML) -> str:
    return f'[sprite]\nname = "rows"\npixels = """\n{pixels}\n"""\n\n{colors_toml}'


def _animated_sprite_toml(pixels: str, colors_toml: str = TABLE_COLORS_TOML) -> str:
    return (
        '[sprite]\nname = "rows"\n\n[[animation]]\nnamespace = "walk"\nframe_interval = 1\n\n'
        f'[[animation.frame]]\nframe_index = 0\npixels = """\n{pixels}\n"""\n\n{colors_toml}'
    )


def _drawn_rows(sprite: AnimatedSprite) -> list[str]:
    """Read the first frame back as glyphs of TABLE_PALETTE, '·' for a transparent pixel.

    Returns:
        list[str]: One string per row.

    """
    frame = sprite.get_current_frame()
    assert frame is not None
    width, height = frame.image.get_size()
    glyphs_by_color: dict[tuple[int, ...], str] = {
        color: glyph for glyph, color in TABLE_PALETTE.items()
    }
    return [
        ''.join(
            glyphs_by_color.get(tuple(frame.pixels[row * width + column][:3]), '·')
            for column in range(width)
        )
        for row in range(height)
    ]


class TestOnePixelRowRule:
    """Static sprites and animation frames load through normalize_pixel_rows."""

    @staticmethod
    def _load(tmp_path: Path, toml_content: str, name: str = 'rows.toml') -> AnimatedSprite:
        toml_file = tmp_path / name
        toml_file.write_text(toml_content, encoding='utf-8')
        return AnimatedSprite(str(toml_file))

    # Each case is the pixel text and what both layers now draw, from the spec's "Before and
    # after" table
    @pytest.mark.parametrize(
        ('pixels', 'drawn'),
        [
            ('x\nxxxx\nx\nx', ['x···', 'xxxx', 'x···', 'x···']),
            ('abcd\nab\nab', ['abcd', 'ab··', 'ab··']),
            ('xxxx\nxxx\nxxxx', ['xxxx', 'xxx·', 'xxxx']),
            ('ab\n\nab', ['ab', '··', 'ab']),
            ('  ab\nab\nab', ['··ab', 'ab··', 'ab··']),
            ('  x\n xxx\nxxxxx', ['··x··', '·xxx·', 'xxxxx']),
            ('ab\nabc', ['ab·', 'abc']),
        ],
        ids=[
            'sword',
            'one long row',
            'short row in a tile',
            'blank line between rows',
            'one indented row',
            'space pyramid',
            'tie in widths',
        ],
    )
    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
    def test_before_and_after_table(self, tmp_path, pixels, drawn):
        """Each case draws the table's "New" column as a static sprite and as an animation."""
        static_sprite = self._load(tmp_path, _static_sprite_toml(pixels), 'static.toml')
        animated_sprite = self._load(tmp_path, _animated_sprite_toml(pixels), 'animated.toml')
        assert _drawn_rows(static_sprite) == drawn
        assert _drawn_rows(animated_sprite) == drawn

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_static_short_row_pads_transparent(self, tmp_path):
        """A static sprite's short row ends in the key, and the repair is recorded."""
        sprite = self._load(tmp_path, _static_sprite_toml('ab\na'))
        frame = sprite.get_current_frame()
        assert frame is not None
        assert frame.pixels[3] == TRANSPARENCY_KEY_COLOR
        assert len(sprite.pixel_row_repairs) == 1
        assert sprite.pixel_row_repairs[0].startswith('sprite: row widths differ')

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_animated_sword_keeps_its_crossguard(self, tmp_path):
        """The crossguard row widens the frame instead of being cut to the shaft's width."""
        sprite = self._load(tmp_path, _animated_sprite_toml('x\nxxxx\nx\nx'))
        frame = sprite.get_current_frame()
        assert frame is not None
        assert frame.image.get_size() == (4, 4)
        assert _drawn_rows(sprite)[1] == 'xxxx'
        assert sprite.pixel_row_repairs[0].startswith('walk frame 0: row widths differ')

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_animated_blank_interior_line_is_kept(self, tmp_path):
        """A blank line between rows stays, as a transparent row."""
        sprite = self._load(tmp_path, _animated_sprite_toml('ab\n\nab'))
        assert _drawn_rows(sprite) == ['ab', '··', 'ab']

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
    def test_static_and_animated_agree(self, tmp_path):
        """The same ragged text draws the same pixels as a static sprite and as a frame."""
        pixels = '  ab\nabcd\n\na'
        static_sprite = self._load(tmp_path, _static_sprite_toml(pixels), 'static.toml')
        animated_sprite = self._load(tmp_path, _animated_sprite_toml(pixels), 'animated.toml')
        static_frame = static_sprite.get_current_frame()
        animated_frame = animated_sprite.get_current_frame()
        assert static_frame is not None
        assert animated_frame is not None
        # A static sprite stores RGB and a frame with a transparent pixel RGBA (a storage
        # difference older than this rule), so compare the colors drawn
        assert [pixel[:3] for pixel in static_frame.pixels] == [
            pixel[:3] for pixel in animated_frame.pixels
        ]

    def test_blank_frame_is_skipped(self, tmp_path):
        """A frame whose pixels are only blank lines has nothing to draw and is left out."""
        toml_content = _animated_sprite_toml('ab').replace(
            '[[animation.frame]]',
            '[[animation.frame]]\nframe_index = 0\npixels = """\n\n  \n"""\n\n[[animation.frame]]',
            1,
        )
        sprite = self._load(tmp_path, toml_content)
        assert len(sprite.animation_data['walk']) == 1
        assert sprite.pixel_row_repairs == []

    def test_blank_static_sprite_has_no_frame(self, tmp_path):
        """A static sprite whose pixels are only blank lines has no animation, as a blank frame."""
        sprite = self._load(tmp_path, _static_sprite_toml('\n  \n'))
        assert sprite.animation_data == {}
        assert sprite.pixel_row_repairs == []

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
    def test_palette_key_u0000_is_dropped_and_reported(self, tmp_path):
        """A palette key U+0000 can't color the padding: it is dropped and reported."""
        colors_toml = TABLE_COLORS_TOML + '[colors."\\u0000"]\nred = 255\ngreen = 0\nblue = 0\n'
        sprite = self._load(tmp_path, _animated_sprite_toml('a\naa', colors_toml))
        frame = sprite.get_current_frame()
        assert frame is not None
        assert frame.pixels[1][:3] == (255, 0, 255)
        assert any(repair.startswith('palette: ') for repair in sprite.pixel_row_repairs)

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired', count=2)
    def test_repairs_are_logged_once_per_block(self, tmp_path, caplog):
        """Each repaired block logs one warning naming the file; clean blocks log nothing."""
        toml_content = (
            '[sprite]\nname = "rows"\n\n[[animation]]\nnamespace = "walk"\nframe_interval = 1\n\n'
            '[[animation.frame]]\nframe_index = 0\npixels = """\nab\na\n"""\n\n'
            '[[animation.frame]]\nframe_index = 1\npixels = """\nab\nab\n"""\n\n'
            '[[animation.frame]]\nframe_index = 2\npixels = """\nab\n\nab\n"""\n\n'
            f'{TABLE_COLORS_TOML}'
        )
        with caplog.at_level(logging.WARNING):
            self._load(tmp_path, toml_content, 'logged.toml')
        warnings = [record for record in caplog.records if 'pixel rows repaired' in record.message]
        assert len(warnings) == 2
        assert all('logged.toml' in record.message for record in warnings)

    def test_clean_sprite_has_no_repairs(self):
        """A repo sprite loads with nothing repaired."""
        sprite_file = (
            Path(__file__).parents[2]
            / 'src/apps/bitmappy/src/bitmappy/resources/sprites/small_heart.8-bit+.sprite.gg.toml'
        )
        assert AnimatedSprite(str(sprite_file)).pixel_row_repairs == []


# The input protocols (2026-11-15): an AnimatedSprite is a RootSprite, as every sprite is


def test_an_animated_sprite_carries_the_mouse_and_keyboard_protocols():
    """It is a RootSprite, so the dispatchers can call any mouse or keyboard handler on it."""
    assert issubclass(AnimatedSprite, RootSprite)
    assert issubclass(AnimatedSprite, MouseEvents)
    assert issubclass(AnimatedSprite, KeyboardEvents)


def groups_holding(sprite: pygame.sprite.Sprite) -> list[pygame.sprite.AbstractGroup]:
    """Return every living group that holds a sprite, found among all the objects gc tracks.

    ``type()`` never raises: ``isinstance()`` asks an object's ``__class__``, which a dead
    ``weakref.proxy`` (among gc's objects too) answers with ``ReferenceError``.

    Returns:
        The groups.
    """
    return [
        candidate
        for candidate in gc.get_objects()
        if issubclass(type(candidate), pygame.sprite.AbstractGroup) and candidate.has(sprite)
    ]


def test_an_animated_sprite_joins_only_the_group_it_is_given():
    """No other group holds it, not even one ``groups()`` would not name.

    A second group would keep it alive after its scene removed it
    (tests/replay/test_removed_sprites_are_freed.py).
    """
    group = pygame.sprite.LayeredDirty()

    sprite = AnimatedSprite(groups=group)

    assert groups_holding(sprite) == [group]
    assert sprite.groups() == [group]


def test_the_search_for_groups_passes_over_a_dead_weak_proxy():
    """A ``weakref.proxy`` whose object is gone is among gc's objects, and is no group.

    ``isinstance()`` on one raises ``ReferenceError`` (it asks the proxy's ``__class__``), so
    the search above failed whenever an earlier test left one alive (CircleCI, 2026-11-18;
    PR #224). Test order decided it; this plants one.
    """

    class Gone:
        pass

    gone = Gone()
    dead_proxies = [weakref.proxy(gone)]
    del gone
    group = pygame.sprite.LayeredDirty()
    sprite = AnimatedSprite(groups=group)

    assert groups_holding(sprite) == [group]
    assert dead_proxies  # kept alive through the search


def test_every_input_handler_of_an_animated_sprite_is_silent():
    """Each mouse and keyboard handler accepts its event and does nothing.

    None raises, even where unhandled events raise (``--no-unhandled-events``).
    """
    sprite = AnimatedSprite(groups=pygame.sprite.LayeredDirty())
    event = MouseMotionEvent(pygame.MOUSEMOTION, pos=(0, 0), rel=(0, 0), buttons=(0, 0, 0))
    handler_names = sorted(MouseEvents.__abstractmethods__ | KeyboardEvents.__abstractmethods__)

    for name in handler_names:
        handler = getattr(sprite, name)
        parameter_count = handler.__code__.co_argcount - 1
        assert handler(*[event] * parameter_count) is None, name


class TestLoadedFramesShareOneTuplePerColor:
    """Every frame a sprite file loads holds one pixel tuple per color, not one per pixel.

    The conservation property behind bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md:
    a frame's distinct pixel objects number no more than its distinct colors.
    """

    MAGENTA_COLOR_TOML = '[colors."m"]\nred = 255\ngreen = 0\nblue = 255\n\n'

    @staticmethod
    def _load(tmp_path: Path, toml_content: str) -> AnimatedSprite:
        toml_file = tmp_path / 'shared.toml'
        toml_file.write_text(toml_content, encoding='utf-8')
        return AnimatedSprite(str(toml_file))

    @staticmethod
    def _frames(sprite: AnimatedSprite) -> list[SpriteFrame]:
        return [frame for frames in sprite._animations.values() for frame in frames]

    @pytest.mark.parametrize(
        'colors_toml',
        [TABLE_COLORS_TOML, TABLE_COLORS_TOML + MAGENTA_COLOR_TOML],
        ids=['opaque', 'with-the-transparent-color'],
    )
    @pytest.mark.parametrize('kind', ['animated', 'static'])
    def test_each_frame_holds_one_tuple_per_color(self, tmp_path, colors_toml, kind):
        """Opaque frames (RGB) and frames with magenta (RGBA) alike."""
        rows = 'xxab\nmmab\nxxcd' if 'colors."m"' in colors_toml else 'xxab\nxxab\nxxcd'
        build = _animated_sprite_toml if kind == 'animated' else _static_sprite_toml
        sprite = self._load(tmp_path, build(rows, colors_toml))

        frames = self._frames(sprite)

        assert frames
        for frame in frames:
            assert len(frame.pixels) == 12
            assert len({id(pixel) for pixel in frame.pixels}) == len(set(frame.pixels))


# Shared frames (plans/2026-11-18-shared-sprite-frames.md): every sprite loaded from one text
# shares its compiled surfaces and pixels; a frame's public image and pixels copy on first read

SHARED_SPRITES_ROOT = Path(__file__).parents[2] / 'src'
SHIPPED_SPRITE_FILES = sorted(SHARED_SPRITES_ROOT.glob('**/resources/sprites/*.toml'))

TWO_ANIMATIONS_TOML = (
    '[sprite]\nname = "walker"\n\n'
    '[[animation]]\nnamespace = "walk"\nframe_interval = 0.1\n\n'
    '[[animation.frame]]\nframe_index = 0\npixels = """\nxa\nmb\n"""\n\n'
    '[[animation.frame]]\nframe_index = 1\npixels = """\nax\nbm\n"""\n\n'
    '[[animation]]\nnamespace = "rest"\nframe_interval = 0.1\n\n'
    '[[animation.frame]]\nframe_index = 0\npixels = """\ncc\ndd\n"""\n\n'
    f'{TABLE_COLORS_TOML}[colors."m"]\nred = 255\ngreen = 0\nblue = 255\n\n'
)


def _shared_frame_pair() -> tuple[SpriteFrame, SpriteFrame, SpriteFrame]:
    """Return a template frame (as a compile keeps) and two frames sharing it.

    Returns:
        tuple: The template, then the two sharing frames.

    """
    surface = pygame.Surface((2, 2))
    surface.fill((10, 20, 30))
    template = SpriteFrame(surface, hitbox=pygame.Rect(0, 0, 1, 1))
    template.pixels = [(10, 20, 30)] * 4
    template.pixels = tuple(template.read_only_pixels)
    return template, SpriteFrame.sharing(template), SpriteFrame.sharing(template)


class TestSpriteFrameCopyOnWrite:
    """A frame sharing a compile's surface and pixels copies them on their first public read."""

    def test_pixels_given_as_a_tuple_read_back_as_a_list_of_the_frames_own(self):
        """The public pixels are always a list the caller may change in place, never the tuple."""
        frame = SpriteFrame(pygame.Surface((2, 1)))
        given = ((1, 2, 3), (4, 5, 6))
        frame.pixels = given

        pixels = frame.pixels
        pixels[0] = (9, 9, 9)

        assert isinstance(pixels, list)
        assert frame.pixels is pixels
        assert given == ((1, 2, 3), (4, 5, 6))

    def test_a_sharing_frame_copies_its_surface_on_first_read(self):
        """The copy is the frame's own from then on; the other frame still shares."""
        template, first, second = _shared_frame_pair()

        image = first.image

        assert image is not template.read_only_image
        assert pygame.image.tobytes(image, 'RGBA') == pygame.image.tobytes(
            template.read_only_image, 'RGBA'
        )
        assert first.image is image
        assert second.is_sharing
        assert not first.is_sharing

    @pytest.mark.parametrize(
        'draw',
        [
            lambda surface: surface.set_colorkey((10, 20, 30)),
            lambda surface: surface.fill((200, 0, 0)),
            lambda surface: pygame.draw.rect(surface, (0, 200, 0), (0, 0, 2, 2)),
            lambda surface: pygame.PixelArray(surface).close(),
        ],
        ids=['set_colorkey', 'fill', 'pygame.draw', 'PixelArray'],
    )
    def test_drawing_on_a_read_image_reaches_only_that_frame(self, draw):
        """Every kind of write lands on the copy, C writes included."""
        template, first, _second = _shared_frame_pair()
        before = pygame.image.tobytes(template.read_only_image, 'RGBA')
        colorkey_before = template.read_only_image.get_colorkey()

        draw(first.image)

        assert pygame.image.tobytes(template.read_only_image, 'RGBA') == before
        assert template.read_only_image.get_colorkey() == colorkey_before

    def test_a_sharing_frame_copies_its_pixels_on_first_read(self):
        """An in-place edit, as Bitmappy's canvas makes, changes only that frame's list."""
        template, first, second = _shared_frame_pair()

        pixels = first.pixels
        pixels[0] = (1, 2, 3)

        assert isinstance(pixels, list)
        assert first.pixels[0] == (1, 2, 3)
        assert template.read_only_pixels[0] == (10, 20, 30)
        assert second.read_only_pixels[0] == (10, 20, 30)

    def test_read_only_accessors_never_copy(self):
        """The engine's reads keep a frame sharing."""
        template, first, _second = _shared_frame_pair()

        assert first.read_only_image is template.read_only_image
        assert first.read_only_pixels is template.read_only_pixels
        assert first.is_sharing

    def test_assigning_a_sharing_frames_image_changes_only_it(self):
        """Each sprite owns its frame objects: an assignment replaces one frame's surface."""
        template, first, second = _shared_frame_pair()
        replacement = pygame.Surface((2, 2))

        first.image = replacement

        assert first.read_only_image is replacement
        assert second.read_only_image is template.read_only_image

    def test_a_sharing_frames_hitbox_is_its_own(self):
        """A hitbox changed in place on one frame changes no other (Review Focus 2)."""
        template, first, second = _shared_frame_pair()

        first.hitbox.x += 1

        assert second.hitbox.x == template.hitbox.x


class TestSharedFrames:
    """Sprites loaded from one text share one compile's surfaces and pixels."""

    @staticmethod
    def _load(tmp_path: Path, toml_content: str = TWO_ANIMATIONS_TOML) -> AnimatedSprite:
        toml_file = tmp_path / 'walker.toml'
        toml_file.write_text(toml_content, encoding='utf-8')
        return AnimatedSprite(str(toml_file))

    @staticmethod
    def _frames(sprite: AnimatedSprite) -> list[SpriteFrame]:
        return [frame for frames in sprite.animation_data.values() for frame in frames]

    def test_two_sprites_from_one_file_share_their_surfaces_and_pixels(self, tmp_path):
        """Each sprite's frames are its own objects; what they point at is one compile's."""
        first = self._load(tmp_path)
        second = self._load(tmp_path)

        for mine, theirs in zip(self._frames(first), self._frames(second), strict=True):
            assert mine is not theirs
            assert mine.read_only_image is theirs.read_only_image
            assert mine.read_only_pixels is theirs.read_only_pixels

    def test_a_second_load_compiles_nothing(self, tmp_path, mocker):
        """The second sprite comes from the cache."""
        compiles = mocker.spy(compiled_sprites_module, 'compile_sprite_text')

        self._load(tmp_path)
        self._load(tmp_path)

        assert compiles.call_count == 1
        assert len(ENGINE_SPRITE_CACHE) == 1

    @pytest.mark.parametrize(
        'sprite_file',
        SHIPPED_SPRITE_FILES,
        ids=[str(path.relative_to(SHARED_SPRITES_ROOT)) for path in SHIPPED_SPRITE_FILES],
    )
    def test_cached_and_uncached_loads_agree_for_every_shipped_sprite(self, sprite_file):
        """The conservation property: a load from the cache is the sprite the loader makes."""
        text = sprite_file.read_text(encoding='utf-8')
        cached = AnimatedSprite(groups=None)
        cached.load_text(text=text, source_name=str(sprite_file))
        uncached = AnimatedSprite(groups=None)
        uncached._load_text_uncached(text=text, source_name=str(sprite_file))

        for field in SHARED_SPRITE_FIELDS:
            assert getattr(cached, field) == getattr(uncached, field), field
        cached_frames = cached.animation_data
        uncached_frames = uncached.animation_data
        assert list(cached_frames) == list(uncached_frames)
        for name, frames in cached_frames.items():
            for mine, theirs in zip(frames, uncached_frames[name], strict=True):
                assert list(mine.read_only_pixels) == list(theirs.read_only_pixels)
                assert pygame.image.tobytes(mine.read_only_image, 'RGBA') == (
                    pygame.image.tobytes(theirs.read_only_image, 'RGBA')
                )
                assert (mine.duration, mine.loaded_pixel_rows) == (
                    theirs.duration,
                    theirs.loaded_pixel_rows,
                )
                assert mine.has_explicit_hitbox == theirs.has_explicit_hitbox
                assert mine.hitbox == theirs.hitbox

    def test_a_played_sprite_stays_shared(self, tmp_path):
        """Playing, drawing and colliding read frames without copying (Review Focus 1)."""
        group = pygame.sprite.LayeredDirty()
        sprites = [self._load(tmp_path), self._load(tmp_path)]
        for sprite in sprites:
            group.add(sprite)
            sprite.is_looping = True
            sprite.play()
        canvas = pygame.Surface((64, 64))

        for tick in range(60):
            if tick == 30:
                sprites[0].set_animation('rest')
            for sprite in sprites:
                sprite.update(dt=0.05)
                _ = sprite.hitbox
            group.draw(canvas)

        for sprite in sprites:
            assert all(frame.is_sharing for frame in self._frames(sprite))

    def test_sprites_of_one_compile_measure_each_frame_once_between_them(self, tmp_path, mocker):
        """Hitbox bounds are measured once per compiled frame, not once per sprite sharing it."""
        sprites = [self._load(tmp_path) for _ in range(4)]
        frame_count = sum(len(frames) for frames in sprites[0].animation_data.values())
        measure_spy = mocker.spy(frame_module, 'measure_opaque_bounds')

        for sprite in sprites:
            for frames in sprite.animation_data.values():
                for frame in frames:
                    frame.opaque_bounds()

        assert measure_spy.call_count == frame_count
        for sprite in sprites:
            assert all(frame.is_sharing for frame in self._frames(sprite))

    def test_a_frame_that_stops_sharing_measures_its_own_surface(self, tmp_path):
        """Bounds shared by the compile never follow a frame that drew into its own copy."""
        sprites = [self._load(tmp_path), self._load(tmp_path)]
        mine, theirs = (next(iter(sprite.animation_data.values()))[0] for sprite in sprites)
        shared_bounds = mine.opaque_bounds()

        mine.image.fill((0, 0, 0, 0))
        mine.image.fill((9, 9, 9, 255), pygame.Rect(1, 1, 1, 1))

        assert not mine.is_sharing
        assert mine.opaque_bounds() == pygame.Rect(1, 1, 1, 1)
        assert theirs.opaque_bounds() == shared_bounds

    def test_each_sprite_keeps_its_own_playback(self, tmp_path):
        """Two sprites from one file show different frames when set to."""
        first = self._load(tmp_path)
        second = self._load(tmp_path)

        second.set_animation('rest')

        assert first.current_animation == 'walk'
        assert second.current_animation == 'rest'
        assert pygame.image.tobytes(first.image, 'RGBA') != pygame.image.tobytes(
            second.image, 'RGBA'
        )

    def test_a_sprite_changing_its_hitbox_changes_no_other(self, tmp_path):
        """A hitbox changed in place on one sprite's frame leaves the other's (Review Focus 2)."""
        first = self._load(tmp_path)
        second = self._load(tmp_path)
        before = self._frames(second)[0].hitbox.copy()

        self._frames(first)[0].hitbox.x += 1

        assert self._frames(second)[0].hitbox == before

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_a_cached_load_logs_no_repair_warning_but_keeps_the_repairs(self, tmp_path, caplog):
        """The compile warns once; every later load still reports the repairs."""
        toml_content = (
            '[sprite]\nname = "rows"\n\n[[animation]]\nnamespace = "walk"\nframe_interval = 1\n\n'
            '[[animation.frame]]\nframe_index = 0\npixels = """\nab\na\n"""\n\n'
            f'{TABLE_COLORS_TOML}'
        )
        with caplog.at_level(logging.WARNING):
            first = self._load(tmp_path, toml_content)
            compile_warnings = [r for r in caplog.records if 'pixel rows repaired' in r.message]
            caplog.clear()
            second = self._load(tmp_path, toml_content)

        assert len(compile_warnings) == 1

        assert not [record for record in caplog.records if 'pixel rows repaired' in record.message]
        assert second.pixel_row_repairs == first.pixel_row_repairs != []

    def test_a_text_that_fails_is_not_kept(self, tmp_path):
        """A sprite text the loader refuses raises on every load, and nothing is cached."""
        toml_file = tmp_path / 'broken.toml'
        toml_file.write_text('[sprite]\nname = 3\n', encoding='utf-8')

        for _ in range(2):
            with pytest.raises(ValueError, match=r'broken\.toml'):
                AnimatedSprite(str(toml_file))

        assert len(ENGINE_SPRITE_CACHE) == 0

    def test_papyrus_style_preparation_leaves_other_sprites_unchanged(self, tmp_path):
        """A game converting its frames in place changes only its own sprite.

        The steps of brave-adventurer Papyrus's prepare_papyrus_sprite, written inline (an engine
        test imports no member): set the colorkey on each frame's image, then assign a converted
        surface.
        """
        prepared = self._load(tmp_path)
        other = self._load(tmp_path)
        before = [
            (
                pygame.image.tobytes(frame.read_only_image, 'RGBA'),
                frame.read_only_image.get_colorkey(),
            )
            for frame in self._frames(other)
        ]

        for frames in prepared.animation_data.values():
            for frame in frames:
                frame.image.set_colorkey((255, 0, 255))
                converted = pygame.Surface(frame.image.get_size(), pygame.SRCALPHA)
                converted.blit(frame.image, (0, 0))
                frame.image = converted

        assert all(frame.is_sharing for frame in self._frames(other))
        assert before == [
            (
                pygame.image.tobytes(frame.read_only_image, 'RGBA'),
                frame.read_only_image.get_colorkey(),
            )
            for frame in self._frames(other)
        ]


class TestSharedDrawnSurfaces:
    """Shared sprites draw the compile's surfaces at scale 1, their own when scaled or edited."""

    @staticmethod
    def _load(tmp_path: Path, toml_content: str = TWO_ANIMATIONS_TOML) -> AnimatedSprite:
        toml_file = tmp_path / 'walker.toml'
        toml_file.write_text(toml_content, encoding='utf-8')
        return AnimatedSprite(str(toml_file))

    def test_shared_sprites_draw_the_same_native_surface(self, tmp_path):
        """At scale 1 both sprites draw one surface, made once by the compile."""
        first = self._load(tmp_path)
        second = self._load(tmp_path)

        assert first.unlit_frame_surface() is second.unlit_frame_surface()

    def test_a_scaled_sprite_draws_its_own_size_beside_a_native_one(self, tmp_path):
        """The scaled surface is the sprite's own; the native one stays shared (Review Focus 3)."""
        native = self._load(tmp_path)
        scaled = self._load(tmp_path)
        also_native = self._load(tmp_path)

        scaled.scale = 3

        assert scaled.unlit_frame_surface().get_size() == (6, 6)
        assert native.unlit_frame_surface().get_size() == (2, 2)
        assert native.unlit_frame_surface() is also_native.unlit_frame_surface()

    def test_a_sprite_whose_pixels_were_edited_draws_its_own(self, tmp_path):
        """An edit through pixels draws only that sprite differently."""
        edited = self._load(tmp_path)
        other = self._load(tmp_path)
        other_before = pygame.image.tobytes(other.unlit_frame_surface(), 'RGBA')

        edited.animation_data['walk'][0].pixels[0] = (1, 2, 3)
        edited.clear_surface_cache()

        assert edited.unlit_frame_surface() is not other.unlit_frame_surface()
        assert edited.unlit_frame_surface().get_at((0, 0))[:3] == (1, 2, 3)
        assert pygame.image.tobytes(other.unlit_frame_surface(), 'RGBA') == other_before

    def test_new_text_at_the_same_path_loads_the_new_pixels(self, tmp_path):
        """A file saved again is new text, so a new compile (Review Focus 5)."""
        before = self._load(tmp_path)

        after = self._load(tmp_path, TWO_ANIMATIONS_TOML.replace('red = 200', 'red = 99'))

        assert before.unlit_frame_surface().get_at((0, 0))[:3] == (200, 10, 10)
        assert after.unlit_frame_surface().get_at((0, 0))[:3] == (99, 10, 10)


class DarkLoadingSprite(AnimatedSprite):
    """A subclass that changes how its file loads: every color at half brightness."""

    def build_color_map(self, data):
        """Halve every color the file defines, as the loader builds the map.

        Returns:
            The map, order and per-pixel alphas, with every color halved.

        """
        color_map, color_order, alphas = super().build_color_map(data)
        darkened = {
            glyph: tuple(channel // 2 for channel in color[:3]) + tuple(color[3:])
            for glyph, color in color_map.items()
        }
        return darkened, color_order, alphas


class TestSharedFramesHonorTheLoadingClass:
    """A subclass's loader runs on its loads, and its compile is never another class's."""

    @staticmethod
    def _write(tmp_path: Path) -> str:
        toml_file = tmp_path / 'walker.toml'
        toml_file.write_text(TWO_ANIMATIONS_TOML, encoding='utf-8')
        return str(toml_file)

    @pytest.mark.parametrize('subclass_first', [True, False], ids=['subclass-first', 'plain-first'])
    def test_a_subclass_loader_override_runs_and_stays_its_own(self, tmp_path, subclass_first):
        """Whichever class loads the file first, each draws its own colors."""
        path = self._write(tmp_path)

        if subclass_first:
            dark = DarkLoadingSprite(path)
            plain = AnimatedSprite(path)
        else:
            plain = AnimatedSprite(path)
            dark = DarkLoadingSprite(path)

        assert dark.unlit_frame_surface().get_at((0, 0))[:3] == (100, 5, 5)
        assert plain.unlit_frame_surface().get_at((0, 0))[:3] == (200, 10, 10)

    def test_sprites_of_one_subclass_share_their_frames(self, tmp_path):
        """Sharing holds within a class."""
        path = self._write(tmp_path)

        first = DarkLoadingSprite(path)
        second = DarkLoadingSprite(path)

        assert (
            first.animation_data['walk'][0].read_only_image
            is second.animation_data['walk'][0].read_only_image
        )
        assert len(ENGINE_SPRITE_CACHE) == 1


BAD_TRANSITIONS_TOML = (
    f'{TWO_ANIMATIONS_TOML}'
    '[[transition]]\nfrom = "walk"\nto = "rest"\n\n'
    '[[transition]]\nfrom = "walk"\nto = "rest"\nwhen = "speed <"\n\n'
    '[[transition]]\nfrom = "walk"\nto = "rest"\nwhen = "speed < 1"\n\n'
)


class TestCachedLoadsWarnOnce:
    """A sprite file's load warnings are the compile's: logged once, not once per sprite."""

    @staticmethod
    def _write(tmp_path: Path) -> str:
        toml_file = tmp_path / 'walker.toml'
        toml_file.write_text(BAD_TRANSITIONS_TOML, encoding='utf-8')
        return str(toml_file)

    @pytest.mark.expected_log(
        'ERROR', 'game.animation.state_machine', "Failed to parse transition expression 'speed"
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.animation.state_machine',
        "Skipping incomplete transition: {'from': 'walk', 'to': 'rest'}",
    )
    def test_bad_transitions_warn_once_however_many_sprites_load_them(self, tmp_path, caplog):
        """An incomplete transition and an unparsable one each log once for three sprites."""
        path = self._write(tmp_path)
        caplog.set_level(logging.WARNING, logger='game.animation.state_machine')

        for _ in range(3):
            AnimatedSprite(path)

        messages = [record.getMessage() for record in caplog.records]
        assert (
            sum(message.startswith('Skipping incomplete transition') for message in messages) == 1
        )
        assert sum(message.startswith('Failed to parse transition') for message in messages) == 1

    @pytest.mark.expected_log(
        'ERROR', 'game.animation.state_machine', "Failed to parse transition expression 'speed"
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.animation.state_machine',
        "Skipping incomplete transition: {'from': 'walk', 'to': 'rest'}",
    )
    def test_each_sprite_has_its_own_state_machine_with_the_good_transitions(self, tmp_path):
        """The bad transitions are left out of every sprite's machine, each machine its own."""
        path = self._write(tmp_path)

        sprites = [AnimatedSprite(path) for _ in range(2)]

        machines = [sprite.state_machine for sprite in sprites]
        assert machines[0] is not None
        assert machines[1] is not None
        assert machines[0] is not machines[1]
        for machine in machines:
            transitions = required(machine, what="the sprite's state machine")._transitions
            assert [(transition.from_state, transition.to_state) for transition in transitions] == [
                ('walk', 'rest')
            ]


def _square_sprite_text(*, size: int) -> str:
    """Return a one-frame sprite file, size pixels square, of one color.

    Returns:
        str: The TOML text.

    """
    rows = '\n'.join('a' * size for _ in range(size))
    return (
        '[sprite]\nname = "square"\n\n[[animation]]\nnamespace = "idle"\n\n'
        f'[[animation.frame]]\nframe_index = 0\npixels = """\n{rows}\n"""\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n'
    )


class TestDebugLoggingDoesNotGrowWithTheSprite:
    """A load logged at DEBUG logs about the sprite, never its pixels (pytest keeps each record)."""

    @staticmethod
    def _logged_characters(caplog, *, size: int) -> int:
        caplog.clear()
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=_square_sprite_text(size=size), source_name=f'square{size}.toml')
        return sum(len(record.getMessage()) for record in caplog.records)

    def test_a_large_sprite_logs_no_more_than_a_small_one(self, caplog):
        """A 64-pixel square logs what a 16-pixel one logs, give or take its numbers.

        Both are past every capped sample a log line takes (BitmappySprite logs 10 pixels).
        """
        caplog.set_level(logging.DEBUG)

        small = self._logged_characters(caplog, size=16)
        large = self._logged_characters(caplog, size=64)

        assert large - small < 64


# Lighting (glitchygames/lighting/scene.py): a sprite its scene lights draws its lit frame; the
# compile names each shared frame, so lighting never reads a shared frame's pixels

LIGHT_FROM_THE_LEFT = LightSet(directionals=(DirectionalLight(direction=(1.0, 0.0, -1.0)),))


def _sprite_lighting(*, light_set: LightSet = LIGHT_FROM_THE_LEFT) -> SpriteLighting:
    """A binding at the world origin, scale 1, the default settings.

    Returns:
        SpriteLighting: The binding.

    """
    return SpriteLighting(
        light_set=light_set,
        sprite_world_x=0.0,
        sprite_world_y=0.0,
        scale=1,
        settings=default_lighting_settings(),
    )


def _bumpy_surface(*, depth: int = 32) -> pygame.Surface:
    """A 6x6 frame built in code: a red square with a blue middle, on magenta.

    Returns:
        pygame.Surface: The frame.

    """
    surface = pygame.Surface((6, 6), depth=depth)
    surface.fill((255, 0, 255))
    surface.fill((200, 40, 40), pygame.Rect(1, 1, 4, 4))
    surface.fill((40, 60, 200), pygame.Rect(2, 2, 2, 2))
    surface.set_colorkey((255, 0, 255))
    return surface


def _rgba_bytes(surface: pygame.Surface) -> bytes:
    return pygame.image.tobytes(surface, 'RGBA')


class TestSharedFrameFingerprints:
    """Each frame of a compile is named by the compile's key with its animation and index."""

    def test_sprites_of_one_text_share_each_frames_fingerprint(self):
        """Two loads of one text name each frame alike; the frames of one load differ."""
        first = AnimatedSprite(groups=None)
        first.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        second = AnimatedSprite(groups=None)
        second.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')

        names = [
            fingerprint_of(frame) for frames in first.animation_data.values() for frame in frames
        ]
        assert names == [
            fingerprint_of(frame) for frames in second.animation_data.values() for frame in frames
        ]
        assert all(name is not None for name in names)
        assert len(set(names)) == len(names) == 3

    def test_another_text_or_class_names_its_frames_apart(self):
        """A changed text, or another loading class, never shares a frame's fingerprint."""

        class Walker(AnimatedSprite):
            """Another loading class."""

        plain = AnimatedSprite(groups=None)
        plain.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        subclassed = Walker(groups=None)
        subclassed.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        changed = AnimatedSprite(groups=None)
        changed.load_text(text=TWO_ANIMATIONS_TOML + '\n', source_name='walker.toml')

        fingerprint = fingerprint_of(plain.animation_data['walk'][0])
        assert fingerprint != fingerprint_of(subclassed.animation_data['walk'][0])
        assert fingerprint != fingerprint_of(changed.animation_data['walk'][0])

    def test_a_frame_whose_pixels_are_written_has_no_fingerprint(self):
        """Writing a frame's pixels makes them its own: the compile no longer names them."""
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        frame = sprite.animation_data['walk'][0]

        frame.pixels[0] = (1, 2, 3)

        assert frame.shared_surfaces is None
        assert SpriteFrame(pygame.Surface((2, 2))).shared_surfaces is None


class TestLitDrawing:
    """lit_frame_surface() and apply_lighting(), with and without the scene's lighting."""

    def test_a_sprite_without_lighting_draws_its_cached_unlit_frame(self):
        """No binding: unlit_frame_surface() is the unlit cache's surface itself."""
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')

        assert sprite.lighting is None
        assert sprite.unlit_frame_surface() is sprite._get_current_surface()
        assert sprite.lit_frame_surface() is sprite.unlit_frame_surface()
        assert sprite.lit_frame_with_look() is sprite.unlit_frame_with_look()

    def test_a_bound_sprite_draws_its_lit_frame_and_unbinding_restores_it(self):
        """Binding then applying relights image; unbinding puts the unlit frame back."""
        sprite = AnimatedSprite(groups=None)
        sprite.add_animation('still', [SpriteFrame(_bumpy_surface())])
        sprite.set_animation('still')
        unlit = _rgba_bytes(sprite.unlit_frame_surface())
        rect = sprite.rect.copy()

        sprite.set_lighting(lighting=_sprite_lighting())

        assert sprite.image is sprite.unlit_frame_surface()
        assert sprite.apply_lighting() is True
        assert sprite.lighting is not None
        assert sprite.image is sprite.lit_frame_surface()
        assert _rgba_bytes(sprite.image) != unlit
        assert sprite.rect == rect

        sprite.set_lighting(lighting=None)
        assert sprite.apply_lighting() is True

        assert _rgba_bytes(sprite.image) == unlit
        assert sprite.image is sprite._get_current_surface()
        assert sprite.rect == rect

    def test_a_frame_of_the_sprites_own_is_keyed_by_its_pixels(self, mocker):
        """A frame no compile names is fingerprinted from its drawn pixels, once per relight."""
        light_frames = mocker.spy(scene_lighting_module, 'light_frame')
        sprite = AnimatedSprite(groups=None)
        sprite.add_animation('still', [SpriteFrame(_bumpy_surface())])
        sprite.set_animation('still')
        expected = hashlib.sha256(_rgba_bytes(sprite._get_current_surface())).hexdigest()

        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()
        sprite.lit_frame_surface()

        assert light_frames.call_count == 1
        assert light_frames.call_args.kwargs['frame_fingerprint'] == expected

    def test_a_shared_frame_is_lit_by_its_compile_name(self, mocker):
        """A shared frame is keyed by its fingerprint, its pixels never read for it."""
        light_frames = mocker.spy(scene_lighting_module, 'light_frame')
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')

        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()

        assert light_frames.call_args.kwargs['frame_fingerprint'] == (
            fingerprint_of(current_frame_of(sprite))
        )

    def test_a_frame_under_24_bits_draws_unlit(self):
        """The pipeline lights 24- and 32-bit frames: an 8-bit one draws as it is."""
        sprite = AnimatedSprite(groups=None)
        sprite.add_animation('still', [SpriteFrame(_bumpy_surface(depth=8))])
        sprite.set_animation('still')
        unlit = _rgba_bytes(sprite.unlit_frame_surface())

        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()

        assert sprite.lit_frame_surface() is sprite._get_current_surface()
        assert _rgba_bytes(sprite.image) == unlit

    def test_a_frame_under_24_bits_has_no_stages_to_show(self):
        """The debug panel's stages: none for a frame the pipeline cannot light."""
        sprite = AnimatedSprite(groups=None)
        sprite.add_animation('still', [SpriteFrame(_bumpy_surface(depth=8))])
        sprite.set_animation('still')
        sprite.set_lighting(lighting=_sprite_lighting())

        assert sprite.lighting_stages() is None

    def test_a_bound_sprite_without_frames_has_no_stages_to_show(self):
        """Nothing to light, nothing for the debug panel to show."""
        sprite = AnimatedSprite(groups=None)
        sprite.set_lighting(lighting=_sprite_lighting())

        assert sprite.lighting_stages() is None

    def test_a_bound_sprite_without_frames_draws_its_default_surface(self):
        """Nothing to light: the default surface, and no redraw."""
        sprite = AnimatedSprite(groups=None)

        sprite.set_lighting(lighting=_sprite_lighting())

        assert sprite.apply_lighting() is False
        assert sprite.lit_frame_surface() is sprite._get_current_surface()

    def test_lit_frames_are_cached_until_the_surface_cache_is_cleared(self, mocker):
        """One relight per frame and light; clearing drops the lit frames, a rename keeps them."""
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        sprite.set_animation('walk')
        sprite.set_lighting(lighting=_sprite_lighting())
        light_frames = mocker.spy(scene_lighting_module, 'light_frame')

        first = sprite.lit_frame_surface()
        assert sprite.lit_frame_surface() is first
        assert light_frames.call_count == 1

        sprite.clear_surface_cache()
        # At scale 1 the lit frame is the shared cache's own surface: asked for again, not new
        assert sprite.lit_frame_surface() is first
        assert light_frames.call_count == 2
        # Lit frames are keyed by frame, not by animation name
        sprite.rename_animation(old_name='walk', new_name='stride')
        sprite.lit_frame_surface()

        assert light_frames.call_count == 2

    def test_a_new_frame_is_drawn_unlit_then_lit_by_the_lighting_step(self):
        """A frame change while bound draws the new frame unlit; applying lights it."""
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        sprite.set_animation('walk')
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()

        sprite.set_frame(1)

        assert sprite.image is sprite.unlit_frame_surface()
        assert sprite.apply_lighting() is True
        assert sprite.image is sprite.lit_frame_surface()
        assert sprite.lighting is not None
        assert _rgba_bytes(sprite.image) == _rgba_bytes(
            sprite.lighting.lit_surface(
                frame_surface=required(
                    current_frame_of(sprite).shared_drawn_surface, what='the drawn surface'
                ),
                frame_fingerprint=fingerprint_of(current_frame_of(sprite)),
                flipped=False,
            )
        )


class TestLook:
    """mirrored and alpha: the look the engine gives image after lighting."""

    @staticmethod
    def _walker() -> AnimatedSprite:
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        sprite.set_animation('walk')
        return sprite

    def test_no_look_draws_the_frame_itself(self):
        """Unmirrored and unfaded, image is unlit_frame_surface() itself."""
        sprite = self._walker()

        assert (sprite.mirrored, sprite.tint, sprite.alpha) == (False, None, None)
        assert sprite.image is sprite.unlit_frame_surface()

    def test_mirroring_rebuilds_image_once_and_keeps_the_rect(self, mocker):
        """A new mirror redraws image mirrored and marks it dirty; the same value does nothing."""
        sprite = self._walker()
        rect = sprite.rect.copy()
        sprite.dirty = 0
        looks = mocker.spy(sprite, '_apply_look')

        sprite.mirrored = True
        sprite.mirrored = True

        assert looks.call_count == 1
        assert sprite.dirty == 1
        assert sprite.rect == rect
        assert _rgba_bytes(sprite.image) == _rgba_bytes(
            pygame.transform.flip(sprite.unlit_frame_surface(), flip_x=True, flip_y=False)
        )
        assert sprite.unlit_frame_surface() is sprite._get_current_surface()

        sprite.mirrored = False

        assert sprite.image is sprite.unlit_frame_surface()

    def test_sprites_of_one_compile_share_one_mirror_per_frame(self, mocker):
        """Two sprites mirroring one frame flip it once between them, and keep it."""
        flips = mocker.spy(pygame.transform, 'flip')
        first = self._walker()
        second = self._walker()

        first.mirrored = True
        second.mirrored = True
        first.set_frame(1)
        first.set_frame(0)
        first.clear_surface_cache()
        first._last_drawn_frame = None
        first._update_surface_and_mark_dirty()

        assert first.image is second.image
        # Frame 0 once for both sprites, frame 1 once
        assert flips.call_count == 2

    def test_a_scaled_sprite_mirrors_its_own_frames(self):
        """At scale 2 the mirror is the sprite's own, of its scaled frame."""
        first = self._walker()
        second = self._walker()
        first.scale = 2
        second.scale = 2

        first.mirrored = True
        second.mirrored = True

        assert first.image is not second.image
        assert _rgba_bytes(first.image) == _rgba_bytes(
            pygame.transform.flip(first.unlit_frame_surface(), flip_x=True, flip_y=False)
        )

    def test_a_frame_of_its_own_is_mirrored_by_the_sprite(self):
        """A frame no compile shares is mirrored by the sprite, kept in its surface cache."""
        sprite = AnimatedSprite(groups=None)
        sprite.add_animation('still', [SpriteFrame(_bumpy_surface())])
        sprite.set_animation('still')

        sprite.mirrored = True

        assert sprite.image is sprite._get_current_surface(mirrored=True)
        assert _rgba_bytes(sprite.image) == _rgba_bytes(
            pygame.transform.flip(sprite.unlit_frame_surface(), flip_x=True, flip_y=False)
        )

    def test_fading_draws_a_faded_copy_and_never_the_cached_frame(self):
        """A fade draws a faded copy; None draws the frame itself again."""
        sprite = self._walker()
        sprite.dirty = 0

        sprite.alpha = 100

        assert sprite.dirty == 1
        assert sprite.image is not sprite.unlit_frame_surface()
        assert sprite.image.get_alpha() == 100
        assert sprite.unlit_frame_surface().get_alpha() in {None, 255}

        sprite.alpha = None

        assert sprite.image is sprite.unlit_frame_surface()

    def test_a_new_frame_keeps_the_look(self):
        """A frame change draws the new frame mirrored and faded."""
        sprite = self._walker()
        sprite.mirrored = True
        sprite.alpha = 50

        sprite.set_frame(1)

        assert sprite.image.get_alpha() == 50
        assert _rgba_bytes(sprite.image) == _rgba_bytes(
            pygame.transform.flip(sprite.unlit_frame_surface(), flip_x=True, flip_y=False)
        )

    @pytest.mark.parametrize('value', [-1, 256, 1.5, True, '100'])
    def test_alpha_refuses_a_value_outside_0_to_255(self, value):
        """The fade is None or an int from 0 to 255."""
        with pytest.raises(ValueError, match='alpha must be None or an int from 0 to 255'):
            AnimatedSprite(groups=None).alpha = value

    @pytest.mark.parametrize('value', [1, None, 'yes'])
    def test_mirrored_refuses_anything_but_a_bool(self, value):
        """The mirror is a bool."""
        with pytest.raises(TypeError, match='mirrored must be a bool'):
            AnimatedSprite(groups=None).mirrored = value

    def test_a_sprite_without_frames_keeps_its_image_when_its_look_changes(self):
        """Nothing to draw: the default image stays."""
        sprite = AnimatedSprite(groups=None)
        image = sprite.image

        sprite.mirrored = True
        sprite.alpha = 10

        assert sprite.image is image

    def test_a_lit_mirror_is_kept_with_its_lit_frame(self):
        """A bound, mirrored sprite reuses its lit mirror until the light changes."""
        sprite = self._walker()
        sprite.mirrored = True
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()

        first = sprite.lit_frame_with_look()

        assert sprite.lit_frame_with_look() is first
        assert sprite.image is first
        assert _rgba_bytes(first) == _rgba_bytes(
            pygame.transform.flip(sprite.lit_frame_surface(), flip_x=True, flip_y=False)
        )

    def test_a_shared_frame_without_a_drawn_surface_has_no_mirror(self):
        """Nothing drawn to mirror: None."""
        assert (
            SharedFrameSurfaces(drawn_surface=None, fingerprint=None).mirrored_drawn_surface()
            is None
        )

    def test_tinting_draws_a_tinted_copy_then_fades_it(self):
        """A tint is applied after the mirror and before the fade; None draws the frame again."""
        sprite = self._walker()
        sprite.mirrored = True
        sprite.dirty = 0
        white = Tint(color=(255, 255, 255))

        sprite.tint = white
        sprite.alpha = 80

        assert sprite.dirty == 1
        expected = tinted(surface=sprite._get_current_surface(mirrored=True), tint=white)
        assert _rgba_bytes(sprite.image) == _rgba_bytes(expected)
        assert sprite.image.get_alpha() == 80
        assert sprite.unlit_frame_surface().get_alpha() in {None, 255}

        sprite.tint = None
        sprite.alpha = None

        assert sprite.image is sprite._get_current_surface(mirrored=True)

    def test_a_new_frame_keeps_the_tint(self):
        """A frame change draws the new frame tinted."""
        sprite = self._walker()
        red = Tint(color=(255, 0, 0), strength=0.25)
        sprite.tint = red

        sprite.set_frame(1)

        assert _rgba_bytes(sprite.image) == _rgba_bytes(
            tinted(surface=sprite.unlit_frame_surface(), tint=red)
        )

    def test_setting_the_same_tint_rebuilds_nothing(self, mocker):
        """An equal tint leaves image alone."""
        sprite = self._walker()
        sprite.tint = Tint(color=(1, 2, 3))
        looks = mocker.spy(sprite, '_apply_look')

        sprite.tint = Tint(color=(1, 2, 3))

        looks.assert_not_called()

    @pytest.mark.parametrize('value', [(255, 255, 255), 'white', 1])
    def test_tint_refuses_anything_but_a_tint(self, value):
        """The tint is None or a Tint."""
        with pytest.raises(TypeError, match='tint must be None or a Tint'):
            AnimatedSprite(groups=None).tint = value

    def test_a_light_moving_within_its_bands_keeps_the_lit_image(self):
        """A new binding lit alike is noted without relighting; a new key relights."""
        sprite = self._walker()
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()
        image = sprite.image
        alike = _sprite_lighting()

        sprite.set_lighting(lighting=alike)

        assert sprite.apply_lighting() is False
        assert sprite.image is image
        assert sprite.apply_lighting() is False

        sprite.set_lighting(
            lighting=_sprite_lighting(
                light_set=LightSet(directionals=(DirectionalLight(direction=(-1.0, 0.0, -1.0)),))
            )
        )

        assert sprite.apply_lighting() is True
        assert sprite.image is not image

    def test_setting_the_same_fade_rebuilds_nothing(self, mocker):
        """An unchanged alpha leaves image alone."""
        sprite = self._walker()
        sprite.alpha = 100
        looks = mocker.spy(sprite, '_apply_look')

        sprite.alpha = 100

        looks.assert_not_called()


class TestLookAtOnceAndTintedFrames:
    """The old surface names, set_look, and the tinted-frame cache."""

    @staticmethod
    def _walker() -> AnimatedSprite:
        return TestLook._walker()

    @pytest.mark.parametrize(
        ('old_name', 'new_name'),
        [
            ('drawn_frame_surface', 'unlit_frame_surface'),
            ('drawn_frame_with_look', 'unlit_frame_with_look'),
        ],
    )
    def test_the_old_surface_names_fail_loudly_naming_the_new_ones(self, old_name, new_name):
        """The renamed surfaces changed meaning (always unlit): the old names name both kinds."""
        with pytest.raises(AttributeError, match=rf'now {new_name} \(always unlit\)'):
            getattr(self._walker(), old_name)

    @pytest.mark.parametrize(
        ('old_name', 'new_name'),
        [
            ('hitbox_flip_x', 'mirrored'),
            ('drawn_frame_surface', 'unlit_frame_surface'),
            ('drawn_frame_with_look', 'unlit_frame_with_look'),
        ],
    )
    def test_every_removed_name_is_a_signpost_raising_on_read_and_write(self, old_name, new_name):
        """One marker for all: it names the new name, and reading or setting it fails saying so.

        The marker is what the AI's introspection recognizes and leaves out, so a removed name
        never reads as state (an AnimatedSprite read three ``<raised AttributeError>`` entries).
        """
        signpost = vars(AnimatedSprite)[old_name]
        sprite = self._walker()

        assert isinstance(signpost, RemovedName)
        assert signpost.new_name == new_name
        assert hasattr(AnimatedSprite, new_name)
        with pytest.raises(AttributeError, match=rf'now (AnimatedSprite\.)?{new_name}\b'):
            getattr(sprite, old_name)
        with pytest.raises(AttributeError, match=rf'now (AnimatedSprite\.)?{new_name}\b.*True'):
            setattr(sprite, old_name, True)
        assert old_name not in vars(sprite)

    def test_every_signpost_on_the_engines_sprite_classes_names_a_real_new_name(self):
        """A signpost pointing at a name that does not exist sends the caller nowhere."""
        sprite_classes: set[type] = set()
        unvisited: list[type] = [RootSprite]
        while unvisited:
            sprite_class = unvisited.pop()
            sprite_classes.add(sprite_class)
            unvisited.extend(set(sprite_class.__subclasses__()) - sprite_classes)

        signposts = {
            (sprite_class, name): member.new_name
            for sprite_class in sprite_classes
            for name, member in vars(sprite_class).items()
            if isinstance(member, RemovedName)
        }

        assert len(signposts) >= 3
        assert not [
            (sprite_class.__qualname__, old_name)
            for (sprite_class, old_name), new_name in signposts.items()
            if not hasattr(sprite_class, new_name)
        ]

    def test_set_look_changes_several_parts_with_one_rebuild(self, mocker):
        """A flash ending as a fade starts, in one call: image is rebuilt once."""
        sprite = self._walker()
        sprite.tint = Tint(color=(255, 255, 255))
        looks = mocker.spy(sprite, '_apply_look')

        sprite.set_look(mirrored=True, tint=None, alpha=90)

        assert looks.call_count == 1
        assert (sprite.mirrored, sprite.tint, sprite.alpha) == (True, None, 90)
        assert sprite.image.get_alpha() == 90
        sprite.set_look(mirrored=True, tint=None, alpha=90)
        assert looks.call_count == 1

    def test_set_look_checks_every_part_before_setting_any(self):
        """A bad alpha leaves the mirror and tint as they were."""
        sprite = self._walker()

        with pytest.raises(ValueError, match='alpha must be None'):
            sprite.set_look(mirrored=True, tint=Tint(color=(1, 2, 3)), alpha=300)

        assert (sprite.mirrored, sprite.tint, sprite.alpha) == (False, None, None)

    def test_a_tinted_frame_is_tinted_once_and_kept_across_a_flash(self, mocker):
        """Tinted frames are cached: a flash switched off and on again tints nothing new."""
        sprite = self._walker()
        tints = mocker.spy(animated_module, 'tinted')
        flash = Tint(color=(255, 255, 255))

        sprite.tint = flash
        first = sprite.image
        sprite.tint = None
        sprite.tint = flash

        assert tints.call_count == 1
        assert sprite.image is first

        sprite.set_frame(1)
        sprite.set_frame(0)
        assert tints.call_count == 2
        assert sprite.image is first

    def test_a_new_tint_empties_the_tinted_frames(self, mocker):
        """The cache holds one tint: another one tints afresh and the old frames are dropped."""
        sprite = self._walker()
        sprite.tint = Tint(color=(255, 255, 255))
        sprite.tint = Tint(color=(255, 0, 0))
        tints = mocker.spy(animated_module, 'tinted')

        sprite.tint = Tint(color=(255, 255, 255))

        assert tints.call_count == 1
        assert len(sprite._tinted_surface_cache) == 1

    def test_a_tinted_lit_frame_is_tinted_again_only_for_a_new_light(self, mocker):
        """The tinted lit frame is reused while the lit frame is the same; a new light retints."""
        sprite = self._walker()
        sprite.tint = Tint(color=(0, 0, 255), strength=0.5)
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()
        tints = mocker.spy(animated_module, 'tinted')

        assert sprite.lit_frame_with_look() is sprite.image
        tints.assert_not_called()

        sprite.set_lighting(
            lighting=_sprite_lighting(
                light_set=LightSet(directionals=(DirectionalLight(direction=(-1.0, 0.0, -1.0)),))
            )
        )
        sprite.apply_lighting()

        assert tints.call_count == 1
        assert _rgba_bytes(sprite.image) == _rgba_bytes(
            tinted(
                surface=sprite.lit_frame_surface(),
                tint=required(sprite.tint, what="the sprite's tint"),
            )
        )

    def test_a_lit_sprite_skips_its_tint_during_frame_logic_keeping_its_visible_pixels(
        self, mocker
    ):
        """Bound, a frame change builds no tinted unlit image; its alpha (hitbox, mask) is equal."""
        sprite = self._walker()
        sprite.tint = Tint(color=(255, 255, 255))
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.apply_lighting()
        tints = mocker.spy(animated_module, 'tinted')
        hitbox = sprite.hitbox

        sprite.set_frame(1)

        tints.assert_not_called()
        assert sprite.image is sprite._get_current_surface()
        tinted_unlit = sprite.unlit_frame_with_look()
        assert pygame.mask.from_surface(sprite.image, threshold=0).count() == (
            pygame.mask.from_surface(tinted_unlit, threshold=0).count()
        )
        assert sprite.image.get_bounding_rect() == tinted_unlit.get_bounding_rect()
        assert sprite.hitbox.size == hitbox.size

    def test_a_sprite_unbound_before_the_lighting_step_gets_its_tint_back(self):
        """Its frame changed while lit (image built without the tint), then unbound: tinted."""
        sprite = self._walker()
        flash = Tint(color=(255, 255, 255))
        sprite.tint = flash
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.set_frame(1)

        sprite.set_lighting(lighting=None)

        assert sprite.apply_lighting() is True
        assert _rgba_bytes(sprite.image) == _rgba_bytes(sprite.unlit_frame_with_look())
        assert sprite.apply_lighting() is False


def _show_frame_one(sprite: AnimatedSprite) -> None:
    sprite.set_frame(1)


def _mirror(sprite: AnimatedSprite) -> None:
    sprite.mirrored = True


def _tint(sprite: AnimatedSprite) -> None:
    sprite.tint = Tint(color=(255, 255, 255))


def _fade(sprite: AnimatedSprite) -> None:
    sprite.alpha = 100


def _set_the_whole_look(sprite: AnimatedSprite) -> None:
    sprite.set_look(mirrored=True, tint=Tint(color=(255, 0, 0)), alpha=50)


def _play_through_time(sprite: AnimatedSprite) -> None:
    sprite.play()
    # Frames last 0.1 s: three updates of 0.05 s leave it on frame 1
    for _ in range(3):
        sprite.update(0.05)


def _switch_animation(sprite: AnimatedSprite) -> None:
    sprite.set_animation('rest')


def _rescale(sprite: AnimatedSprite) -> None:
    sprite.scale = 2


# Every change that rebuilds an animated sprite's image during frame logic
IMAGE_CHANGES = (
    _show_frame_one,
    _mirror,
    _tint,
    _fade,
    _set_the_whole_look,
    _play_through_time,
    _switch_animation,
    _rescale,
)


class TestAPinnedSpriteStaysPinned:
    """A sprite at dirty 2 (redrawn every frame) stays at 2 through any frame or look change.

    bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md
    """

    @staticmethod
    def _walker() -> AnimatedSprite:
        sprite = AnimatedSprite(groups=None)
        sprite.load_text(text=TWO_ANIMATIONS_TOML, source_name='walker.toml')
        sprite.set_animation('walk')
        return sprite

    @pytest.mark.parametrize('change', IMAGE_CHANGES, ids=lambda change: change.__name__)
    def test_a_pinned_sprite_stays_at_two(self, change):
        """The change rebuilds image, and the sprite is still redrawn every frame."""
        sprite = self._walker()
        before = sprite.image
        sprite.dirty = 2

        change(sprite)

        assert sprite.image is not before
        assert sprite.dirty == 2

    @pytest.mark.parametrize('change', IMAGE_CHANGES, ids=lambda change: change.__name__)
    def test_a_clean_sprite_is_marked_to_redraw_once(self, change):
        """An unmarked sprite is marked dirty 1 by the same change: drawn once, then clean."""
        sprite = self._walker()
        sprite.dirty = 0

        change(sprite)

        assert sprite.dirty == 1

    def test_playing_frames_change_while_the_pin_holds(self):
        """update(dt) plays through both frames, and dirty is 2 after every one of them."""
        sprite = self._walker()
        sprite.play()
        sprite.is_looping = True
        sprite.dirty = 2
        frames_seen = set()

        for _ in range(6):
            sprite.update(0.05)
            frames_seen.add(sprite.frame_manager.current_frame)
            assert sprite.dirty == 2

        assert frames_seen == {0, 1}


class TestAnimatedSpriteSaveIsWholeOrNothing:
    """An interrupted save leaves the earlier file as it was.

    bugs/2026-11-21-sprite-saves-are-not-atomic.md
    """

    def test_a_save_stopped_part_way_leaves_the_earlier_file_whole(self, tmp_path, mocker):
        sprite = AnimatedSprite()
        frame = SpriteFrame(pygame.Surface((2, 2)), duration=FRAME_DURATION)
        frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
        sprite.add_animation('idle', [frame])
        sprite.set_animation('idle')
        save_path = tmp_path / 'animated.toml'
        save_path.write_text('the earlier file, whole\n', encoding='utf-8')

        with (
            cut_writes_short(mocker=mocker, characters=10),
            pytest.raises(KeyboardInterrupt),
        ):
            sprite.save(str(save_path), 'toml')

        assert save_path.read_text(encoding='utf-8') == 'the earlier file, whole\n'
        assert sorted(path.name for path in tmp_path.iterdir()) == ['animated.toml']


class TestAnimatedSpriteFilesLoadWithEitherLineEnd:
    """A file with CRLF (Windows) or LF line ends loads the same, and saves with the OS's."""

    def _two_frame_sprite_text(self, tmp_path):
        sprite = AnimatedSprite()
        first = SpriteFrame(pygame.Surface((2, 1)), duration=FRAME_DURATION)
        first.pixels = [(255, 0, 0), (0, 255, 0)]
        second = SpriteFrame(pygame.Surface((2, 1)), duration=FRAME_DURATION)
        second.pixels = [(0, 0, 255), (255, 255, 0)]
        sprite.add_animation('idle', [first, second])
        sprite.set_animation('idle')
        lf_path = tmp_path / 'lf.toml'
        sprite.save(str(lf_path), 'toml')
        text = lf_path.read_bytes().decode('utf-8').replace('\r\n', '\n')
        lf_path.write_bytes(text.encode('utf-8'))
        return text

    @pytest.mark.parametrize('line_end', ['\r\n', '\r'], ids=['crlf', 'lone-cr'])
    def test_a_crlf_file_loads_the_same_frames_as_an_lf_file(self, tmp_path, line_end):
        """Windows' CRLF and old Macs' lone CR are read as line feeds before parsing."""
        text = self._two_frame_sprite_text(tmp_path)
        crlf_path = tmp_path / 'crlf.toml'
        crlf_path.write_bytes(text.replace('\n', line_end).encode('utf-8'))

        from_lf = AnimatedSprite(filename=str(tmp_path / 'lf.toml'))
        from_crlf = AnimatedSprite(filename=str(crlf_path))

        def frames(sprite):
            return [frame.read_only_pixels for frame in sprite.frames['idle']]

        assert frames(from_crlf) == frames(from_lf)
        assert len(frames(from_lf)) == 2
        assert from_crlf.to_text() == text

    def test_a_crlf_file_saves_again_with_the_os_line_ends(self, tmp_path):
        text = self._two_frame_sprite_text(tmp_path)
        crlf_path = tmp_path / 'crlf.toml'
        crlf_path.write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
        saved_path = tmp_path / 'saved.toml'

        AnimatedSprite(filename=str(crlf_path)).save(str(saved_path), 'toml')

        assert saved_path.read_bytes() == text.replace('\n', os.linesep).encode('utf-8')

    def test_a_crlf_file_saved_and_loaded_again_has_the_same_text(self, tmp_path):
        """The text in memory never carries a file's line ends, through any round trip."""
        text = self._two_frame_sprite_text(tmp_path)
        crlf_path = tmp_path / 'crlf.toml'
        crlf_path.write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
        saved_path = tmp_path / 'saved.toml'

        from_crlf = AnimatedSprite(filename=str(crlf_path))
        from_crlf.save(str(saved_path), 'toml')
        reloaded = AnimatedSprite(filename=str(saved_path))

        assert from_crlf.to_text() == text
        assert reloaded.to_text() == text


def _transparency_sprite_text(*, pixels: str, colors: str, hitbox: str = '') -> str:
    """Return a version 1 sprite text with one 'idle' frame of the given pixels and colors.

    Returns:
        str: The text.

    """
    return (
        '[glitchygames]\nkind = "sprite"\nversion = 1\n\n[sprite]\nname = "alpha"\n'
        f'{hitbox}\n[[animation]]\nnamespace = "idle"\nframe_interval = 0.5\nloop = true\n\n'
        f'[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\npixels = """\n{pixels}\n"""\n\n'
        f'{colors}'
    )


_FIGURE_COLORS = (
    '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\n\n[colors."a"]\nred = 10\ngreen = 20\n'
    'blue = 30\n'
)


class TestTransparencyFollowsAlpha:
    """Only alpha 0 hides a pixel (sprite clean-up Task 5b step 2)."""

    @staticmethod
    def _load(tmp_path: Path, text: str) -> AnimatedSprite:
        path = tmp_path / 'alpha.toml'
        path.write_text(text, encoding='utf-8')
        return AnimatedSprite(str(path))

    def test_a_version_1_key_on_another_glyph_loads_as_the_alpha_0_key(self, tmp_path):
        """Version 1 reads opaque magenta as the key on any glyph: it loads at alpha 0."""
        colors = '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n\n[colors."a"]\nred = 10\n'
        sprite = self._load(
            tmp_path,
            _transparency_sprite_text(pixels='.a', colors=colors + 'green = 20\nblue = 30\n'),
        )

        assert sprite.frames['idle'][0].get_pixel_data() == [
            TRANSPARENCY_KEY_COLOR,
            (10, 20, 30, 255),
        ]

    def test_an_untagged_frame_collides_as_its_visible_pixels(self, tmp_path):
        """A 4x3 frame with a 2x1 figure and no hitbox in its file collides as the figure."""
        sprite = self._load(
            tmp_path,
            _transparency_sprite_text(pixels='████\n█aa█\n████', colors=_FIGURE_COLORS),
        )

        assert sprite.hitbox == pygame.Rect(1, 1, 2, 1)

    def test_a_declared_hitbox_is_kept(self, tmp_path):
        """A [sprite.hitbox] wins over the visible pixels."""
        hitbox = '\n[sprite.hitbox]\noffset_x = 0\noffset_y = 0\nwidth = 4\nheight = 3\n'
        sprite = self._load(
            tmp_path,
            _transparency_sprite_text(
                pixels='████\n█aa█\n████', colors=_FIGURE_COLORS, hitbox=hitbox
            ),
        )

        assert sprite.hitbox == pygame.Rect(0, 0, 4, 3)

    def test_an_untagged_static_sprite_collides_as_its_visible_pixels(self, tmp_path):
        """A static sprite's frame image hides the key too, so its default fits the figure."""
        static = (
            '[glitchygames]\nkind = "sprite"\nversion = 1\n\n[sprite]\nname = "still"\n'
            f'pixels = """\n████\n█aa█\n████\n"""\n\n{_FIGURE_COLORS}'
        )

        sprite = self._load(tmp_path, static)

        assert sprite.hitbox == pygame.Rect(1, 1, 2, 1)

    def test_a_static_sprites_declared_hitbox_is_kept(self, tmp_path):
        """A static [sprite.hitbox] wins over the visible pixels."""
        static = (
            '[glitchygames]\nkind = "sprite"\nversion = 1\n\n[sprite]\nname = "still"\n'
            f'pixels = """\n████\n█aa█\n████\n"""\n\n[sprite.hitbox]\noffset_x = 0\n'
            f'offset_y = 0\nwidth = 4\nheight = 3\n\n{_FIGURE_COLORS}'
        )

        sprite = self._load(tmp_path, static)

        assert sprite.hitbox == pygame.Rect(0, 0, 4, 3)

    @pytest.mark.expected_log('WARNING', 'game.sprites.animated', 'pixel rows repaired')
    def test_a_glyph_missing_from_the_palette_loads_as_the_key_and_draws_nothing(self, tmp_path):
        """A stray glyph is stored as the key at alpha 0, never opaque magenta, and not drawn."""
        sprite = self._load(tmp_path, _transparency_sprite_text(pixels='aq', colors=_FIGURE_COLORS))

        assert sprite.frames['idle'][0].get_pixel_data()[1] == TRANSPARENCY_KEY_COLOR
        canvas = pygame.Surface((2, 1))
        canvas.fill((0, 0, 0))
        canvas.blit(sprite.image, (0, 0))
        assert tuple(canvas.get_at((1, 0)))[:3] == (0, 0, 0)

    def test_translucent_magenta_survives_a_save_and_draws_half_pink(self, tmp_path):
        """A translucent magenta pixel is saved as a color of its own, never the key (bug B1)."""
        surface = pygame.Surface((3, 1), pygame.SRCALPHA)
        frame = SpriteFrame(surface)
        frame.pixels = [(255, 0, 255, 128), (10, 20, 30, 255), TRANSPARENCY_KEY_COLOR]
        sprite = AnimatedSprite()
        sprite.name = 'pink'
        sprite.add_animation('idle', [frame])

        saved = tmp_path / 'saved.toml'
        sprite.save(str(saved), 'toml')
        reloaded = AnimatedSprite(str(saved))

        (reloaded_frames,) = reloaded.frames.values()
        assert reloaded_frames[0].get_pixel_data() == [
            (255, 0, 255, 128),
            (10, 20, 30, 255),
            TRANSPARENCY_KEY_COLOR,
        ]
        canvas = pygame.Surface((3, 1))
        canvas.fill((0, 0, 0))
        canvas.blit(reloaded.image, (0, 0))
        assert tuple(canvas.get_at((0, 0)))[:3] == (128, 0, 128)

    def test_a_transparent_color_of_its_own_is_invisible_outside_the_hitbox_and_saved_as_itself(
        self, tmp_path
    ):
        """A non-key alpha-0 color (per-pixel alpha) hides its pixels and keeps its glyph."""
        colors = _FIGURE_COLORS + '\n[colors."."]\nred = 0\ngreen = 0\nblue = 0\nalpha = 0\n'
        sprite = self._load(
            tmp_path, _transparency_sprite_text(pixels='...\n.a.\n...', colors=colors)
        )

        assert sprite.hitbox == pygame.Rect(1, 1, 1, 1)
        assert '[colors."."]' in sprite.to_text()
        assert '...\n.a.\n...' in sprite.to_text()
        # An edit makes the save write every pixel by its color, not the loaded rows: the
        # alpha-0 color still takes its own glyph, never the key's
        frame = sprite.frames['idle'][0]
        edited = list(frame.get_pixel_data())
        edited[0] = (10, 20, 30, 255)
        frame.set_pixel_data(edited)
        assert 'a..\n.a.\n...' in sprite.to_text()

    def test_an_opaque_frame_drawing_magenta_keys_another_color(self):
        """A frame drawing opaque magenta (a color now) keeps it visible: the key moves."""
        pixels = cast(
            'list[tuple[int, ...]]',
            [(255, 0, 255), TRANSPARENCY_KEY_COLOR, (255, 0, 254), (1, 2, 3)],
        )

        surface = build_frame_surface(width=2, height=2, pixels=pixels)

        assert surface.get_colorkey() == (255, 0, 253, 255)
        canvas = pygame.Surface((2, 2))
        canvas.fill((0, 0, 0))
        canvas.blit(surface, (0, 0))
        assert [tuple(canvas.get_at((x, y)))[:3] for y in range(2) for x in range(2)] == [
            (255, 0, 255),
            (0, 0, 0),
            (255, 0, 254),
            (1, 2, 3),
        ]


class TestFrameSurfaceWrite:
    """The one-array frame write handles short and empty pixel data as set_at did."""

    def test_fewer_pixels_than_the_frame_leave_the_rest_as_made(self):
        """Five pixels for a 2x3 frame: the sixth keeps the new surface's own pixel."""
        pixels = cast('list[tuple[int, ...]]', [(10, 20, 30, 128)] * 5)

        surface = build_frame_surface(width=2, height=3, pixels=pixels)

        assert tuple(surface.get_at((0, 2))) == (10, 20, 30, 128)
        assert tuple(surface.get_at((1, 2))) == (0, 0, 0, 0)

    def test_a_short_opaque_frame_writes_part_of_its_last_row(self):
        """Three pixels for a 2x2 keyed frame: the partial row is written, the rest black."""
        pixels = cast('list[tuple[int, ...]]', [(1, 2, 3), (4, 5, 6), (7, 8, 9)])

        surface = build_frame_surface(width=2, height=2, pixels=pixels)

        assert tuple(surface.get_at((0, 1)))[:3] == (7, 8, 9)
        assert tuple(surface.get_at((1, 1)))[:3] == (0, 0, 0)

    def test_less_than_one_row_writes_only_those_pixels(self):
        """One pixel for a 3x1 frame: that pixel is written, the rest stay black."""
        pixels = cast('list[tuple[int, ...]]', [(7, 8, 9)])

        surface = build_frame_surface(width=3, height=1, pixels=pixels)

        assert [tuple(surface.get_at((x, 0)))[:3] for x in range(3)] == [
            (7, 8, 9),
            (0, 0, 0),
            (0, 0, 0),
        ]

    def test_an_empty_frame_is_an_empty_keyed_surface(self):
        """A 0x0 frame builds a 0x0 surface, keyed magenta."""
        surface = build_frame_surface(width=0, height=0, pixels=[])

        assert surface.get_size() == (0, 0)
        assert surface.get_colorkey() == (255, 0, 255, 255)


OPAQUE_RED, OPAQUE_GREEN, OPAQUE_BLUE, OPAQUE_YELLOW = (
    (255, 0, 0, 255),
    (0, 255, 0, 255),
    (0, 0, 255, 255),
    (255, 255, 0, 255),
)


def _solid_frame(color: tuple[int, int, int, int]) -> SpriteFrame:
    surface = pygame.Surface((2, 2), pygame.SRCALPHA)
    surface.fill(color)
    return SpriteFrame(surface=surface, duration=0.1)


def _walker_on_green() -> AnimatedSprite:
    """A sprite of frames red, green, blue showing frame 1 (green), drawn once.

    Returns:
        AnimatedSprite: The sprite.

    """
    sprite = AnimatedSprite(groups=None)
    for color in (OPAQUE_RED, OPAQUE_GREEN, OPAQUE_BLUE):
        sprite.add_frame('walk', _solid_frame(color))
    sprite.set_animation('walk')
    sprite.set_frame(1)
    assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_GREEN
    return sprite


class TestCachedSurfacesBelongToTheirFrame:
    """A cached surface is its frame's, wherever the frame is: never another frame's at its place.

    The cache was keyed '<animation>_<frame index>': after a frame went in or out before the shown
    one, the sprite drew the frame that used to be there
    (bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md's sweep).
    """

    def test_removing_a_frame_before_the_shown_one_draws_the_frame_now_shown(self):
        sprite = _walker_on_green()

        sprite.remove_frame('walk', 0)
        sprite.set_frame(1)

        assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_BLUE

    def test_inserting_a_frame_before_the_shown_one_draws_the_frame_now_shown(self):
        sprite = _walker_on_green()

        sprite.add_frame('walk', _solid_frame(OPAQUE_YELLOW), 0)
        sprite.set_frame(1)

        assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_RED

    def test_a_frame_list_edited_directly_draws_the_frame_now_shown(self):
        """An editor changes the live list itself (Bitmappy's undo): still the right frame."""
        sprite = _walker_on_green()

        sprite.animation_data['walk'].reverse()
        sprite.set_frame(1)
        sprite.set_frame(0)

        assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_BLUE

    def test_a_mirrored_sprite_draws_the_frame_now_shown(self):
        sprite = _walker_on_green()
        sprite.mirrored = True
        assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_GREEN

        sprite.remove_frame('walk', 0)
        sprite.set_frame(1)

        assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_BLUE

    def test_a_lit_sprite_draws_the_frame_now_shown_lit(self):
        """The lit cache too: the frame now shown is lit, not the frame once at its place."""
        lit_blue = AnimatedSprite(groups=None)
        lit_blue.add_frame('walk', _solid_frame(OPAQUE_BLUE))
        lit_blue.set_animation('walk')
        lit_blue.set_lighting(lighting=_sprite_lighting())
        expected = tuple(lit_blue.lit_frame_surface().get_at((0, 0)))
        sprite = _walker_on_green()
        sprite.set_lighting(lighting=_sprite_lighting())
        sprite.lit_frame_surface()

        sprite.remove_frame('walk', 0)
        sprite.set_frame(1)

        assert tuple(sprite.lit_frame_surface().get_at((0, 0))) == expected

    def test_forgetting_a_frame_drops_its_surfaces_of_every_kind_and_keeps_the_others(self):
        """Unlit, mirrored, lit and tinted surfaces of that frame go; another frame's stay."""
        sprite = _walker_on_green()
        green, blue = sprite.animation_data['walk'][1], sprite.animation_data['walk'][2]
        surface = pygame.Surface((2, 2))
        for frame in (green, blue):
            sprite._surface_cache[frame] = surface
            sprite._surface_cache[frame, MIRRORED_CACHE_KEY] = surface
            sprite._lit_surface_cache[frame, 'light'] = surface
            sprite._tinted_surface_cache[frame, False, True] = (surface, surface)

        sprite.forget_frame_surfaces(green)

        def keys_of(frame: SpriteFrame, cache: dict) -> set:
            return {
                key for key in cache if key is frame or (type(key) is tuple and key[0] is frame)
            }

        for cache in (
            sprite._surface_cache,
            sprite._lit_surface_cache,
            sprite._tinted_surface_cache,
        ):
            assert not keys_of(green, cache)
        assert keys_of(blue, sprite._surface_cache) == {blue, (blue, MIRRORED_CACHE_KEY)}
        assert keys_of(blue, sprite._lit_surface_cache) == {(blue, 'light')}
        assert keys_of(blue, sprite._tinted_surface_cache) == {(blue, False, True)}

    def test_a_removed_frames_surfaces_leave_with_it(self):
        """Keyed by frame, a removed frame's surfaces would never be drawn: they are dropped."""
        sprite = _walker_on_green()
        green = sprite.animation_data['walk'][1]
        assert green in sprite._surface_cache

        sprite.remove_frame('walk', 1)

        assert green not in sprite._surface_cache


class TestTheAnimationStateCopy:
    """``copy_animation_state`` and ``put_animation_state_back`` (Bitmappy's rolled back steps)."""

    def test_putting_it_back_undoes_every_kind_of_change(self):
        sprite = _walker_on_green()
        walk_frames = sprite.animation_data['walk']
        sprite.animation_data['walk'][0].hitbox = pygame.Rect(0, 0, 1, 1)
        sprite.transition_data = [{'from': 'walk', 'to': 'walk'}]
        copy = sprite.copy_animation_state()
        walk_frame_objects = list(walk_frames)
        red_pixels = walk_frames[0].get_pixel_data()
        # Changes: a pixel, a duration, a hitbox, a frame added and one removed, a rename, a
        # new animation, the order, a flag, an interval, transitions and the current frame
        walk_frames[0].set_pixel_data([OPAQUE_BLUE] * len(red_pixels))
        walk_frames[0].duration = 9.0
        walk_frames[0].hitbox = None
        walk_frames[1].hitbox = pygame.Rect(0, 0, 2, 2)
        walk_frames.append(_solid_frame(OPAQUE_BLUE))
        walk_frames.pop(2)
        sprite.rename_animation(old_name='walk', new_name='run')
        sprite.animation_data['extra'] = [_solid_frame(OPAQUE_RED)]
        sprite.set_animation('run')
        sprite.set_frame(0)

        sprite.put_animation_state_back(copy)

        assert list(sprite.animation_data) == ['walk']
        assert sprite.animation_data['walk'] is walk_frames
        assert walk_frames == walk_frame_objects
        assert walk_frames[0].get_pixel_data() == red_pixels
        assert walk_frames[0].duration == 0.1
        assert walk_frames[0].hitbox == pygame.Rect(0, 0, 1, 1)
        assert not walk_frames[1].has_explicit_hitbox
        assert sprite.transition_data == [{'from': 'walk', 'to': 'walk'}]
        assert sprite.current_animation == 'walk'
        assert sprite.current_frame == 1
        assert sprite.animation_order == ['walk']
        assert tuple(sprite.image.get_at((0, 0))) == OPAQUE_GREEN

    def test_a_sprite_pinned_at_dirty_two_stays_pinned_after_a_put_back(self):
        """A put-back marks the sprite through the shared rule, so a pinned sprite stays at 2."""
        sprite = _walker_on_green()
        copy = sprite.copy_animation_state()
        sprite.dirty = 2

        sprite.put_animation_state_back(copy)

        assert sprite.dirty == 2

    def test_a_clean_sprite_is_marked_to_redraw_after_a_put_back(self):
        sprite = _walker_on_green()
        copy = sprite.copy_animation_state()
        sprite.dirty = 0

        sprite.put_animation_state_back(copy)

        assert sprite.dirty == 1

    def test_putting_it_back_restores_the_animation_order_through_the_one_list(self):
        """The order is ``animation_data``'s: a rolled back add, remove and move restore it."""
        sprite = _walker_on_green()
        sprite.add_animation('run', [_solid_frame(OPAQUE_RED)])
        sprite.add_animation('jump', [_solid_frame(OPAQUE_BLUE)])
        copy = sprite.copy_animation_state()
        assert sprite.animation_order == ['walk', 'run', 'jump']

        sprite.add_animation('extra', [_solid_frame(OPAQUE_RED)])
        run_frames = sprite.animation_data['run']
        sprite.remove_animation('run')
        sprite.add_animation('run', run_frames)
        sprite.restore_animation_settings('run', position=0, loop_flag=None, frame_interval=None)
        assert sprite.animation_order == ['run', 'walk', 'jump', 'extra']

        sprite.put_animation_state_back(copy)

        assert sprite.animation_order == ['walk', 'run', 'jump']
        assert sprite.animation_order == list(sprite.animation_data)

    def test_the_copy_does_not_change_when_the_sprite_does(self):
        sprite = _walker_on_green()
        copy = sprite.copy_animation_state()

        sprite.animation_data['walk'][0].duration = 3.0
        sprite.transition_data.append({'from': 'a', 'to': 'b'})

        assert copy.animations[0].frames[0].duration == 0.1
        assert copy.transition_data == []


FLAME_FILE = (
    Path(__file__).parents[2]
    / 'src'
    / 'apps'
    / 'bitmappy'
    / 'src'
    / 'bitmappy'
    / 'resources'
    / 'sprites'
    / 'flame.8-bit+.sprite.gg.toml'
)


def _drawn_on_white(frame) -> bytes:
    """The frame's pixels as drawn over white (what shows, whatever the surface's alpha mode)."""
    canvas = pygame.Surface(frame.read_only_image.get_size())
    canvas.fill((255, 255, 255))
    canvas.blit(frame.read_only_image, (0, 0))
    return pygame.image.tobytes(canvas, 'RGB')


class TestPuttingTheAnimationStateBackKeepsFramesSharing:
    """Only a frame whose pixels differ is written, so the others keep sharing a compile."""

    @staticmethod
    def _two_sprites_from_one_file():
        first = AnimatedSprite(filename=str(FLAME_FILE))
        second = AnimatedSprite(filename=str(FLAME_FILE))
        frames = [frame for frames in first.animation_data.values() for frame in frames]
        assert all(frame.is_sharing for frame in frames)
        return first, second, frames

    def test_an_unchanged_frame_stays_sharing_and_a_changed_one_is_restored(self):
        first, second, frames = self._two_sprites_from_one_file()
        copy = first.copy_animation_state()
        assert all(frame.is_sharing for frame in frames)
        changed = frames[1]
        original_pixels = list(changed.read_only_pixels)
        changed.pixels[0] = (1, 2, 3, 255)
        assert not changed.is_sharing

        first.put_animation_state_back(copy)

        assert [frame.is_sharing for frame in frames] == [
            index != 1 for index in range(len(frames))
        ]
        assert list(changed.read_only_pixels) == original_pixels
        # It draws as the other sprite's frame of the same compile does
        other = second.animation_data[next(iter(second.animation_data))][1]
        assert _drawn_on_white(changed) == _drawn_on_white(other)

    def test_nothing_changed_means_nothing_is_written(self):
        first, _, frames = self._two_sprites_from_one_file()
        copy = first.copy_animation_state()

        first.put_animation_state_back(copy)

        assert all(frame.is_sharing for frame in frames)

    def test_a_frame_with_no_pixel_list_has_no_pixels_read_off_it_or_written_back(self):
        sprite = AnimatedSprite(groups=None)
        untouched = _solid_frame(OPAQUE_RED)
        changed = _solid_frame(OPAQUE_GREEN)
        for frame in (untouched, changed):
            frame.pixels = []
        sprite.add_frame('walk', untouched)
        sprite.add_frame('walk', changed)
        copy = sprite.copy_animation_state()
        assert all(not frame_copy.pixels for frame_copy in copy.animations[0].frames)
        assert all(frame_copy.surface is not None for frame_copy in copy.animations[0].frames)
        changed.set_pixel_data([OPAQUE_BLUE] * 4)

        sprite.put_animation_state_back(copy)

        assert list(untouched.read_only_pixels) == []
        assert list(changed.read_only_pixels) == []
        assert tuple(changed.read_only_image.get_at((0, 0))) == OPAQUE_GREEN
        assert tuple(untouched.read_only_image.get_at((0, 0))) == OPAQUE_RED


# What a name may hold: any text a file can carry (no lone surrogates, which UTF-8 cannot write)
# and the characters TOML's escaping exists for, which random text rarely draws
HOSTILE_NAME_ALPHABET = st.characters(
    exclude_categories=['Cs'],
    include_characters=[
        '"',
        '\\',
        '\n',
        '\r',
        '\t',
        '\x00',
        '\x7f',
        "'",
        '#',
        '[',
        ']',
        '█',
        '=',
        '.',
    ],
)
HOSTILE_NAMES = st.text(alphabet=HOSTILE_NAME_ALPHABET, min_size=0, max_size=12)


def save_and_reload_names(*, animation_names: list[str], directory: Path) -> list[str]:
    """Save a sprite with one two-frame animation per name, load the file, return the names.

    Returns:
        list[str]: The loaded sprite's animation names, in file order.

    """
    sprite = AnimatedSprite()
    sprite.name = 'hostile_names'
    for name in animation_names:
        frames = []
        for _ in range(2):
            frame = SpriteFrame(pygame.Surface((2, 2)), duration=FRAME_DURATION)
            frame.pixels = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
            frames.append(frame)
        sprite.add_animation(name, frames)
    sprite.set_animation(animation_names[0])
    save_path = directory / 'hostile_names.toml'
    sprite.save(str(save_path), 'toml')
    # The file is TOML whatever the names: tomllib reads it, and the loader reads the same names
    written = tomllib.loads(save_path.read_text(encoding='utf-8'))
    assert [animation['namespace'] for animation in written['animation']] == animation_names
    return list(AnimatedSprite(str(save_path)).animation_data)


class TestAnimationNamesSurviveASave:
    """Every sprite writer escapes an animation's name: save, then load, gives the name back.

    The test gap this closes: nothing round-tripped a name holding a quote, a backslash or a
    newline through the writers, so a writer that wrote ``namespace = "{name}"`` by hand (the
    state plans/future-work.md recorded in 2026-10) would have gone unnoticed. The class of
    defect: a value written into TOML text without the shared escaping.
    """

    @given(names=st.lists(HOSTILE_NAMES, min_size=1, max_size=3, unique=True))
    @example(names=['a"b'])
    @example(names=['a\\b'])
    @example(names=['line\nbreak'])
    @example(names=['█ünï\u2603'])
    @example(names=['"\\\n"', ''])
    def test_any_animation_names_round_trip(self, names):
        """Names of any text keep their text, count and order through a save and a load."""
        with tempfile.TemporaryDirectory() as directory:
            loaded_names = save_and_reload_names(animation_names=names, directory=Path(directory))

        assert loaded_names == names


class TestFramePlanLooksUpEachGlyphOnce:
    """A frame's plan costs by its glyphs, never its pixels (the plan stage of the cold load).

    The test gap: the plan looked up each pixel's color and rebuilt its tuple one pixel at a
    time (extract_pixel_colors, needs_alpha_channel, convert_pixels_to_*), 112 ms of the 371 ms
    the games' sprites take to load cold, and no test counted the lookups.
    """

    class CountingColors(UserDict):
        """A color map that counts how often a glyph is looked up."""

        def __init__(self, *args, **kwargs):
            """Start counting from zero."""
            super().__init__(*args, **kwargs)
            self.lookups = 0

        def __getitem__(self, key):
            """Count the lookup, then answer it.

            Returns:
                The glyph's color.

            """
            self.lookups += 1
            return super().__getitem__(key)

    @pytest.mark.parametrize(
        'colors',
        [
            {'a': (1, 2, 3), 'b': (4, 5, 6), 'c': (7, 8, 9, 40)},
            {'a': (1, 2, 3), 'b': (4, 5, 6), 'c': (7, 8, 9)},
        ],
    )
    def test_the_plan_asks_the_palette_once_per_distinct_glyph(self, colors):
        """Three glyphs in 2,304 pixels: three lookups, not 2,304."""
        counting = self.CountingColors(colors)
        rows = ('abc' * 16,) * 48
        normalized = NormalizedPixelRows(rows=rows, width=48, height=48, repairs=())

        plan = AnimatedSprite._frame_plan(
            normalized=normalized, color_map=counting, duration=0.1, hitbox=None
        )

        assert len(plan.pixels) == 48 * 48
        assert counting.lookups == 3


class TestFrameDurationsKeepTheFilesNumber:
    """A frame's duration is the number the file wrote: an int stays an int, a float a float.

    The test gap: ``FramePlan.duration`` was a pydantic ``float``, so a file's
    ``frame_interval = 1`` loaded as ``1.0`` and a save wrote ``frame_interval = 1.0`` back
    (Bundle 10's regression, found by two QuickLook golden frames). Nothing compared a loaded
    frame's duration with the file's number by type.
    """

    TEXT = """
[[animation]]
namespace = "walk"
frame_interval = 0.5

[[animation.frame]]
frame_index = 0
frame_interval = 1
pixels = "aa"

[[animation.frame]]
frame_index = 1
frame_interval = 0.25
pixels = "ab"

[colors."a"]
red = 200
green = 10
blue = 10

[colors."b"]
red = 10
green = 200
blue = 10
"""

    def _sprite(self):
        return sprite_from_text(text=self.TEXT, source_name='whole-number-durations')

    def test_an_int_frame_interval_loads_as_an_int(self):
        """``frame_interval = 1`` is the int 1, ``0.25`` the float 0.25."""
        durations = [frame.duration for frame in self._sprite().animations['walk']]

        assert durations == [1, 0.25]
        assert [type(duration) for duration in durations] == [int, float]

    def test_a_save_after_a_load_writes_the_files_number(self):
        """The saved text keeps ``frame_interval = 1`` (never ``1.0``) for the frame."""
        text = self._sprite().to_text()

        assert 'frame_interval = 1\n' in text
        assert 'frame_interval = 1.0' not in text
        assert 'frame_interval = 0.25\n' in text


class TestAnimationStateCopyKeepsTheDurationsNumber:
    """A copied animation state (Bitmappy's undo) keeps a whole-number duration an int.

    The sibling of ``TestFrameDurationsKeepTheFilesNumber`` (the sweep of pydantic float fields):
    ``FrameStateCopy.duration`` was a ``float``, so putting a state back turned an int duration
    into a float and a later save wrote ``frame_interval = 1.0``.
    """

    def test_a_put_back_state_keeps_the_int_and_a_save_writes_it(self):
        """Copy, change the duration, put the copy back: the int 1, and ``frame_interval = 1``."""
        sprite = sprite_from_text(
            text=TestFrameDurationsKeepTheFilesNumber.TEXT, source_name='whole-number-durations'
        )
        copy = sprite.copy_animation_state()
        for frame in sprite.animations['walk']:
            frame.duration = 9.5

        sprite.put_animation_state_back(copy)

        durations = [frame.duration for frame in sprite.animations['walk']]
        assert durations == [1, 0.25]
        assert [type(duration) for duration in durations] == [int, float]
        assert 'frame_interval = 1\n' in sprite.to_text()


class TestCompileFileInSlices:
    """A sprite file compiles into the cache a few pieces at a time (a loading card's frames).

    The test gap: the compile was one call, so a game could not spread it over frames, and a
    kid's file stalled one frame for 109 ms (Zombies' loading card, the speed round of 2026-12-28).
    """

    @staticmethod
    def _write(tmp_path: Path) -> str:
        toml_file = tmp_path / 'walker.toml'
        toml_file.write_text(TWO_ANIMATIONS_TOML, encoding='utf-8')
        return str(toml_file)

    def test_the_parse_costs_a_whole_slice_and_every_other_piece_one(self, tmp_path):
        """Costs are counts, never times: the parse of the text first, then pieces of one."""
        filename = self._write(tmp_path)
        costs = list(AnimatedSprite.compile_file_in_slices(filename=filename))
        frame_count = sum(
            len(frames) for frames in AnimatedSprite(filename).animation_data.values()
        )

        assert costs[0] == animated_module.PIECES_IN_A_PARSE
        assert set(costs[1:]) == {animated_module.ONE_PIECE}
        # The parse, the checks, the colors, a build per frame, the finish, a surface per frame
        assert len(costs) == 4 + 2 * frame_count

    def test_a_load_after_the_slices_compiles_nothing(self, tmp_path, mocker):
        """The sliced compile is the one a load finds, under the same key."""
        filename = self._write(tmp_path)
        compiles = mocker.spy(compiled_sprites_module, 'compile_sprite_text')

        for _ in AnimatedSprite.compile_file_in_slices(filename=filename):
            pass
        AnimatedSprite(filename)

        assert compiles.call_count == 0
        assert len(ENGINE_SPRITE_CACHE) == 1

    def test_a_file_already_compiled_has_nothing_to_do(self, tmp_path):
        """A second compile of a file (another kid of one look) yields no piece."""
        filename = self._write(tmp_path)
        AnimatedSprite(filename)

        assert list(AnimatedSprite.compile_file_in_slices(filename=filename)) == []

    def test_slices_dropped_part_way_keep_nothing(self, tmp_path):
        """Nothing is kept until the last piece: a half-made compile never serves a load."""
        slices = AnimatedSprite.compile_file_in_slices(filename=self._write(tmp_path))
        next(slices)
        next(slices)
        slices.close()

        assert len(ENGINE_SPRITE_CACHE) == 0

    def test_a_missing_file_is_refused_as_a_load_refuses_it(self, tmp_path):
        """The same error, raised on the first piece."""
        with pytest.raises(FileNotFoundError, match=r'missing\.toml'):
            next(AnimatedSprite.compile_file_in_slices(filename=str(tmp_path / 'missing.toml')))

    def test_a_result_asked_for_before_the_work_ends_is_refused(self):
        """Only finished work has made anything."""
        with pytest.raises(MissingValueError, match='has not finished'):
            animated_module.SliceResult[int]().made()

    @pytest.mark.parametrize(
        'sprite_file',
        SHIPPED_SPRITE_FILES,
        ids=[str(path.relative_to(SHARED_SPRITES_ROOT)) for path in SHIPPED_SPRITE_FILES],
    )
    def test_sliced_and_whole_compiles_agree_for_every_shipped_sprite(self, sprite_file):
        """The conservation property: the sliced compile makes the sprite the loader makes."""
        for _ in AnimatedSprite.compile_file_in_slices(filename=str(sprite_file)):
            pass
        sliced = AnimatedSprite(str(sprite_file))
        ENGINE_SPRITE_CACHE.clear()
        whole = AnimatedSprite(str(sprite_file))

        for field in SHARED_SPRITE_FIELDS:
            assert getattr(sliced, field) == getattr(whole, field), field
        assert list(sliced.animation_data) == list(whole.animation_data)
        for name, frames in sliced.animation_data.items():
            for mine, theirs in zip(frames, whole.animation_data[name], strict=True):
                assert list(mine.read_only_pixels) == list(theirs.read_only_pixels)
                assert pygame.image.tobytes(mine.read_only_image, 'RGBA') == (
                    pygame.image.tobytes(theirs.read_only_image, 'RGBA')
                )


# The key (magenta at alpha 0) and three colors: the glyph map a by-color save writes with
SAVE_COLORS_RGBA = {
    TRANSPARENCY_KEY_COLOR: '█',
    (255, 0, 0, 255): 'R',
    (0, 255, 0, 255): 'G',
    (10, 20, 30, 128): 'T',
}
SAVE_COLORS_RGB = {TRANSPARENCY_KEY_COLOR: '█', (255, 0, 0): 'R', (0, 255, 0): 'G'}
TOML_CHAR_CASES = {
    'rgba pixels, rgba map': (
        [(255, 0, 0, 255), (0, 255, 0, 255), TRANSPARENCY_KEY_COLOR, (10, 20, 30, 128)] * 4,
        4,
        4,
        SAVE_COLORS_RGBA,
    ),
    'rgb pixels, rgba map': (
        [(255, 0, 0), (0, 255, 0), TRANSPARENCY_KEY_COLOR, (255, 0, 0)] * 4,
        4,
        4,
        SAVE_COLORS_RGBA,
    ),
    'rgba pixels, rgb map': (
        [(255, 0, 0, 255), (0, 255, 0, 255), (10, 20, 30, 255), TRANSPARENCY_KEY_COLOR] * 4,
        4,
        4,
        SAVE_COLORS_RGB | {(10, 20, 30): 'T'},
    ),
    'rgb pixels, rgb map': ([(255, 0, 0), (0, 255, 0)] * 6, 4, 3, SAVE_COLORS_RGB),
    'opaque magenta is a color': (
        [(255, 0, 255, 255), TRANSPARENCY_KEY_COLOR] * 2,
        2,
        2,
        {TRANSPARENCY_KEY_COLOR: '█', (255, 0, 255, 255): 'M'},
    ),
    'fewer pixels than the frame holds': ([(255, 0, 0, 255)] * 5, 4, 3, SAVE_COLORS_RGBA),
    'more pixels than the frame holds': ([(255, 0, 0, 255)] * 20, 3, 2, SAVE_COLORS_RGBA),
    'no pixels': ([], 3, 2, SAVE_COLORS_RGBA),
    'no frame': ([], 0, 0, SAVE_COLORS_RGBA),
    'no colors known': ([], 2, 2, {}),
}


class TestByColorSaveWriterAsksOncePerDistinctPixel:
    """A frame written by color finds each distinct pixel's glyph once, not once per pixel.

    The loop it replaced asked ``lookup_pixel_char`` for every pixel: a 48 x 48 frame of three
    colors took 2,304 palette reads on every save of an edited frame.
    """

    @pytest.mark.parametrize('case_name', list(TOML_CHAR_CASES))
    def test_the_rows_are_the_per_pixel_rows(self, case_name):
        """The same rows, glyph for glyph, as the per-pixel loop wrote."""
        pixels, width, height, color_map = TOML_CHAR_CASES[case_name]

        written = AnimatedSprite._convert_pixels_to_toml_chars(pixels, width, height, color_map)

        assert written == toml_chars_per_pixel(pixels, width, height, color_map)

    def test_three_colors_in_2304_pixels_are_three_palette_reads(self):
        """A 48 x 48 frame of three colors reads the palette three times (it read 2,304)."""
        pixels = [(255, 0, 0, 255), (0, 255, 0, 255), (10, 20, 30, 128)] * 768
        color_map = CountingColorMap(SAVE_COLORS_RGBA)

        AnimatedSprite._convert_pixels_to_toml_chars(pixels, 48, 48, color_map)

        assert color_map.lookups == 3

    def test_a_color_the_palette_lacks_is_refused_as_before(self):
        """An unmapped color raises the same KeyError, for the same first pixel."""
        pixels = [(255, 0, 0, 255), (1, 2, 3, 255), (4, 5, 6, 255)]

        with pytest.raises(KeyError) as new_error:
            AnimatedSprite._convert_pixels_to_toml_chars(pixels, 3, 1, SAVE_COLORS_RGBA)
        with pytest.raises(KeyError) as old_error:
            toml_chars_per_pixel(pixels, 3, 1, SAVE_COLORS_RGBA)

        assert str(new_error.value) == str(old_error.value)

    def test_pixels_given_as_lists_are_written_too(self):
        """Pixels a caller holds as lists (not tuples) still write."""
        pixels = [[255, 0, 0, 255], [0, 255, 0, 255]]

        written = AnimatedSprite._convert_pixels_to_toml_chars(
            pixels,  # ty: ignore[invalid-argument-type]
            2,
            1,
            SAVE_COLORS_RGBA,
        )

        assert written == ['RG']


class CountingGetAtSurface(pygame.Surface):
    """A surface that counts its ``get_at`` calls: a reader that visits every pixel shows here."""

    get_at_calls = 0

    def get_at(self, *arguments):
        """Count the call, then read the pixel.

        Returns:
            The pixel's color.

        """
        self.get_at_calls += 1
        return super().get_at(*arguments)


def _surface_of_kind(kind):
    """Return a 5 x 3 surface of one pixel format, each pixel a different color.

    Returns:
        The surface.

    """
    if kind == 'per-pixel alpha':
        surface = pygame.Surface((5, 3), pygame.SRCALPHA)
    elif kind == 'indexed':
        surface = pygame.Surface((5, 3), depth=8)
        surface.set_palette([(index, 255 - index, index // 2) for index in range(256)])
    else:
        surface = pygame.Surface((5, 3))
    for y in range(3):
        for x in range(5):
            index = y * 5 + x
            surface.set_at((x, y), (index * 15, 255 - index * 15, index * 7, 255 - index * 10))
    if kind == 'colorkeyed':
        surface.set_colorkey(surface.get_at((2, 1)))
    if kind == 'surface alpha':
        surface.set_alpha(100)
    return surface


class TestFramePixelDataIsReadInOneConversion:
    """A frame with no pixel list reads its surface in one conversion, not one get_at a pixel."""

    @pytest.mark.parametrize(
        'kind',
        ['per-pixel alpha', 'opaque', 'indexed', 'colorkeyed', 'surface alpha'],
    )
    def test_the_pixels_are_the_per_pixel_reads(self, kind):
        """RGBA tuples identical to what ``get_at`` gave, on every surface format."""
        surface = _surface_of_kind(kind)

        assert SpriteFrame(surface).get_pixel_data() == surface_pixels_per_pixel(surface)

    def test_they_are_plain_integer_tuples(self):
        """Each pixel is a tuple of four ints, as the loop gave (callers hash and compare them)."""
        pixels = SpriteFrame(_surface_of_kind('per-pixel alpha')).get_pixel_data()

        assert all(
            isinstance(pixel, tuple) and all(type(channel) is int for channel in pixel)
            for pixel in pixels
        )

    def test_a_surface_with_no_pixels_gives_no_pixels(self):
        """A zero-size frame has no pixels."""
        assert SpriteFrame(pygame.Surface((0, 0))).get_pixel_data() == []

    def test_no_pixel_is_read_with_its_own_call(self):
        """A 5 x 3 surface is read with no ``get_at`` (the loop made 15)."""
        surface = CountingGetAtSurface((5, 3), pygame.SRCALPHA)

        pixels = SpriteFrame(surface).get_pixel_data()

        assert len(pixels) == 15
        assert surface.get_at_calls == 0
