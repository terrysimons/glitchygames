"""Comprehensive tests for AnimatedCanvasSprite in glitchygames/tools/bitmappy.py.

Targets the AnimatedCanvasSprite class (starts at line 3219) which has ~2100 lines
of testable methods including initialization, frame navigation, panning, pixel
operations, and rendering state management.
"""

import tomllib
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import (
    make_frame_without_a_pixel_list,
    make_real_canvas,
)
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    load_sprite_into_open_canvas,
    running_editor_manager,
    running_editor_with_posted_input,
)

from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.canvas_interfaces import (
    AnimatedCanvasInterface,
    AnimatedCanvasRenderer,
    AnimatedSpriteSerializer,
    MockPixelEvent,
    MockTrigger,
)
from bitmappy.models import AIRequestState
from bitmappy.pixel_sprite import BitmapPixelSprite
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.engine_context import EngineContext
from glitchygames.render_target import set_render_target
from glitchygames.sprites.animated import (
    MIRRORED_CACHE_KEY,
    AnimatedSprite,
    FrameAnchor,
    SpriteFrame,
)
from glitchygames.sprites.sprite_text import sprite_from_text
from tests.sprites.frame_surface_reference import (
    CountingSurface,
    canvas_surface_pixel_by_pixel,
    surface_identity,
)

if TYPE_CHECKING:
    from pathlib import Path

# Constants
CANVAS_SIZE = 4
PIXEL_COUNT = 16  # 4x4
PIXEL_WIDTH = 16
PIXEL_HEIGHT = 16
MAGENTA_RGBA = (255, 0, 255, 255)
MAGENTA_RGB = (255, 0, 255)
RED_RGBA = (255, 0, 0, 255)
GREEN_RGBA = (0, 255, 0, 255)
BLUE_RGBA = (0, 0, 255, 255)
BLACK_RGBA = (0, 0, 0, 255)
RED_RGB = (255, 0, 0)


EVERY_FIELD_SPRITE_TEXT = '''[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "walker"
description = "A walker"
tags = ["player"]
frame_anchor = "bottom"
color_budget = "8-bit+"
color_palette = "32-bit RGBA"

[sprite.hitbox]
offset_x = 0
offset_y = 0
width = 2
height = 2

[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0

[colors.R]
red = 255
green = 0
blue = 0

[[animation]]
namespace = "walk"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "walk"
frame_index = 0
pixels = """
RR
RR
"""

[animation.frame.hitbox]
offset_x = 0
offset_y = 0
width = 1
height = 1

[[animation.frame]]
namespace = "walk"
frame_index = 1
frame_interval = 0.25
pixels = """
R█
█R
"""

[[animation]]
namespace = "jump"
frame_interval = 0.5
loop = false

[[animation.frame]]
namespace = "jump"
frame_index = 0
pixels = """
██
RR
"""

[[transition]]
from = "walk"
to = "jump"
when = "timer > 2.0"

[swatches.livery.helmet]
colors = ["R"]
role = "primary"
'''


def _canvas_over_a_sprite_with_every_field():
    """A canvas over a loaded sprite that has every optional field a save can write.

    Returns:
        A tuple of (AnimatedCanvasSprite, AnimatedSprite).

    """
    animated_sprite = sprite_from_text(text=EVERY_FIELD_SPRITE_TEXT, source_name='every field')
    canvas = AnimatedCanvasSprite(
        animated_sprite=animated_sprite,
        name='Every Field',
        x=10,
        y=20,
        pixels_across=2,
        pixels_tall=2,
        pixel_width=PIXEL_WIDTH,
        pixel_height=PIXEL_HEIGHT,
    )
    return canvas, animated_sprite


def _key_paths_of(document: dict[str, Any], *, prefix: str = '') -> set[str]:
    """The dotted path of every key of a document, a list of tables as its tables' keys.

    Returns:
        set[str]: The paths, such as ``sprite.hitbox.width`` or ``animation.frame.pixels``.

    """
    paths: set[str] = set()
    for key, value in document.items():
        path = f'{prefix}{key}'
        tables = value if isinstance(value, list) else [value]
        nested = [table for table in tables if isinstance(table, dict)]
        if nested and key not in {'colors', 'swatches', 'tags'}:
            for table in nested:
                paths |= _key_paths_of(table, prefix=f'{path}.')
        else:
            paths.add(path)
    return paths


def _set_the_sprite_hitbox(sprite):
    sprite.default_hitbox = pygame.Rect(1, 1, 1, 1)


def _set_a_frame_hitbox(sprite):
    sprite._animations['walk'][0].hitbox = pygame.Rect(1, 0, 1, 1)


def _flip_a_loop_flag(sprite):
    sprite._loop_flags['jump'] = True


def _reverse_the_animation_order(sprite):
    sprite._animations = dict(reversed(sprite._animations.items()))


def _rename_the_sprite(sprite):
    sprite.name = 'runner'


def _describe_the_sprite(sprite):
    sprite.description = 'A runner'


def _retag_the_sprite(sprite):
    sprite.tags = ['enemy']


def _move_the_frame_anchor(sprite):
    sprite.frame_anchor = FrameAnchor.TOP


def _change_the_color_budget(sprite):
    sprite.color_budget = 'Modern'


def _change_the_color_palette(sprite):
    sprite.color_palette = '8-bit'


def _change_a_color(sprite):
    sprite._animations['walk'][0].set_pixel_data([(0, 0, 255, 255)] * 4)


def _change_a_frame_pixel(sprite):
    sprite._animations['jump'][0].set_pixel_data([(0, 0, 255, 255)] * 4)


def _change_the_frame_interval(sprite):
    sprite._animation_frame_intervals['walk'] = 0.75


def _change_a_frame_duration(sprite):
    sprite._animations['walk'][1].duration = 0.4


def _rename_an_animation(sprite):
    sprite.rename_animation(old_name='jump', new_name='leap')


def _change_a_transition(sprite):
    sprite.transition_data[0]['when'] = 'timer > 3.0'


def _change_a_game_table(sprite):
    sprite._game_tables['swatches']['livery']['helmet']['role'] = 'secondary'


# Every key path a save writes for EVERY_FIELD_SPRITE_TEXT, with a change that touches only it
CHANGES_BY_WRITTEN_KEY_PATH = {
    'sprite.name': _rename_the_sprite,
    'sprite.description': _describe_the_sprite,
    'sprite.tags': _retag_the_sprite,
    'sprite.frame_anchor': _move_the_frame_anchor,
    'sprite.color_budget': _change_the_color_budget,
    'sprite.color_palette': _change_the_color_palette,
    'sprite.hitbox.offset_x': _set_the_sprite_hitbox,
    'sprite.hitbox.offset_y': _set_the_sprite_hitbox,
    'sprite.hitbox.width': _set_the_sprite_hitbox,
    'sprite.hitbox.height': _set_the_sprite_hitbox,
    'colors': _change_a_color,
    'animation.namespace': _rename_an_animation,
    'animation.frame_interval': _change_the_frame_interval,
    'animation.loop': _flip_a_loop_flag,
    'animation.frame.namespace': _rename_an_animation,
    'animation.frame.frame_index': _reverse_the_animation_order,
    'animation.frame.frame_interval': _change_a_frame_duration,
    'animation.frame.pixels': _change_a_frame_pixel,
    'animation.frame.hitbox.offset_x': _set_a_frame_hitbox,
    'animation.frame.hitbox.offset_y': _set_a_frame_hitbox,
    'animation.frame.hitbox.width': _set_a_frame_hitbox,
    'animation.frame.hitbox.height': _set_a_frame_hitbox,
    'transition.from': _change_a_transition,
    'transition.to': _change_a_transition,
    'transition.when': _change_a_transition,
    'swatches': _change_a_game_table,
}


class CanvasConfig(NamedTuple):
    """Configuration for creating an AnimatedCanvasSprite in tests."""

    pixels_across: int = CANVAS_SIZE
    pixels_tall: int = CANVAS_SIZE
    pixel_width: int = PIXEL_WIDTH
    pixel_height: int = PIXEL_HEIGHT
    animation_name: str = 'idle'
    frame_count: int = 3


DEFAULT_CANVAS_CONFIG = CanvasConfig()


def _make_animated_sprite_with_frames(animation_name='idle', frame_count=3, frame_size=CANVAS_SIZE):
    """Create an AnimatedSprite with the given number of frames.

    Args:
        animation_name: Name of the animation to create.
        frame_count: Number of frames to add.
        frame_size: Width and height of each frame.

    Returns:
        AnimatedSprite with frames added and animation set.

    """
    animated_sprite = AnimatedSprite()
    frames = []
    pixel_count = frame_size * frame_size
    for frame_index in range(frame_count):
        surface = pygame.Surface((frame_size, frame_size))
        frame = SpriteFrame(surface)
        # Each frame gets a slightly different color to distinguish them
        color = (frame_index * 50, frame_index * 30, frame_index * 20, 255)
        frame_pixels = cast('list[tuple[int, ...]]', [color] * pixel_count)
        frame.set_pixel_data(frame_pixels)
        frames.append(frame)
    animated_sprite.add_animation(animation_name, frames)
    animated_sprite.set_animation(animation_name)
    return animated_sprite


def _make_canvas(mocker, config=DEFAULT_CANVAS_CONFIG):
    """Create an AnimatedCanvasSprite with minimal mocked dependencies.

    Args:
        mocker: The pytest-mock mocker fixture.
        config: Canvas configuration parameters.

    Returns:
        A tuple of (AnimatedCanvasSprite, AnimatedSprite).

    """
    animated_sprite = _make_animated_sprite_with_frames(
        animation_name=config.animation_name,
        frame_count=config.frame_count,
        frame_size=config.pixels_across,
    )

    canvas = AnimatedCanvasSprite(
        animated_sprite=animated_sprite,
        name='Test Canvas',
        x=0,
        y=0,
        pixels_across=config.pixels_across,
        pixels_tall=config.pixels_tall,
        pixel_width=config.pixel_width,
        pixel_height=config.pixel_height,
    )

    return canvas, animated_sprite


class TestInitializeDimensions:
    """Test _initialize_dimensions pure math method."""

    def test_initialize_dimensions_basic(self, mocker):
        """Test basic dimension initialization returns correct width and height."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=8,
                pixels_tall=8,
                pixel_width=10,
                pixel_height=10,
            ),
        )
        assert canvas.pixels_across == 8
        assert canvas.pixels_tall == 8
        assert canvas.pixel_width == 10
        assert canvas.pixel_height == 10

    def test_initialize_dimensions_rectangular(self, mocker):
        """Test dimensions for a non-square canvas."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=16,
                pixels_tall=8,
                pixel_width=4,
                pixel_height=8,
            ),
        )
        assert canvas.pixels_across == 16
        assert canvas.pixels_tall == 8
        assert canvas.pixel_width == 4
        assert canvas.pixel_height == 8

    def test_initialize_dimensions_computes_canvas_size(self, mocker):
        """Test that canvas surface dimensions are pixels_across * pixel_width."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=4,
                pixels_tall=4,
                pixel_width=16,
                pixel_height=16,
            ),
        )
        # The image should be pixels_across * pixel_width by pixels_tall * pixel_height
        expected_width = 4 * 16
        expected_height = 4 * 16
        assert canvas.image.get_width() == expected_width
        assert canvas.image.get_height() == expected_height

    def test_initialize_dimensions_small_pixel_size(self, mocker):
        """Test dimensions with pixel size of 1."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=32,
                pixels_tall=32,
                pixel_width=1,
                pixel_height=1,
            ),
        )
        assert canvas.pixel_width == 1
        assert canvas.pixel_height == 1


class TestInitializePixelArrays:
    """Test _initialize_pixel_arrays method."""

    def test_the_canvas_keeps_no_dirty_pixel_list(self, mocker):
        """The per-pixel dirty list is gone: nothing read it (BUGS.md #178 item 15)."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(pixels_across=4, pixels_tall=4))
        assert not hasattr(canvas, 'dirty_pixels')

    def test_background_color_set(self, mocker):
        """Test background color is set to gray."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(pixels_across=4, pixels_tall=4))
        assert canvas.background_color == (128, 128, 128)

    def test_active_color_set(self, mocker):
        """Test active color is set to black RGBA."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(pixels_across=4, pixels_tall=4))
        assert canvas.active_color == BLACK_RGBA


class TestUpdateBorderThickness:
    """Test _update_border_thickness method."""

    def test_normal_pixel_size_has_border(self, mocker):
        """Test border thickness is 1 for normal pixel sizes."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=4,
                pixels_tall=4,
                pixel_width=16,
                pixel_height=16,
            ),
        )
        assert canvas.border_thickness == 1

    def test_small_pixel_size_disables_border(self, mocker):
        """Test border is disabled for pixel size <= 2."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=4,
                pixels_tall=4,
                pixel_width=2,
                pixel_height=2,
            ),
        )
        assert canvas.border_thickness == 0

    def test_large_sprite_disables_border(self, mocker):
        """Test border is disabled for sprites >= 128 pixels across."""
        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=128,
                pixels_tall=128,
                pixel_width=4,
                pixel_height=4,
                frame_count=1,
            ),
        )
        assert canvas.border_thickness == 0

    def test_border_thickness_change_clears_pixel_cache(self, mocker):
        """Test that changing border thickness clears BitmapPixelSprite.PIXEL_CACHE."""
        # Set up initial cache entry
        cached_key = ((1, 2, 3), 99)
        BitmapPixelSprite.PIXEL_CACHE[cached_key] = pygame.Surface((1, 1))

        canvas, _ = _make_canvas(
            mocker,
            config=CanvasConfig(
                pixels_across=4,
                pixels_tall=4,
                pixel_width=16,
                pixel_height=16,
            ),
        )
        # Manually trigger a border thickness change
        canvas.pixel_width = 2
        canvas.pixel_height = 2
        canvas._update_border_thickness()
        # Cache should be cleared on thickness change
        assert cached_key not in BitmapPixelSprite.PIXEL_CACHE


class TestSetFrame:
    """Test set_frame method."""

    def test_set_frame_updates_current_frame(self, mocker):
        """Test set_frame changes current_frame."""
        canvas, _ = _make_canvas(mocker)
        canvas.set_frame(2)
        assert canvas.current_frame == 2

    def test_set_frame_marks_manual_selection(self, mocker):
        """Test set_frame sets _manual_frame_selected flag."""
        canvas, _ = _make_canvas(mocker)
        canvas.set_frame(1)
        # When animation was not playing, should stay True
        assert canvas._manual_frame_selected is True

    def test_set_frame_pauses_animation(self, mocker):
        """Test set_frame pauses the animated sprite."""
        canvas, animated_sprite = _make_canvas(mocker)
        animated_sprite.play()
        assert animated_sprite.is_playing is True
        canvas.set_frame(1)
        # After set_frame, animation should be restarted since it was playing
        assert animated_sprite.is_playing is True

    def test_set_frame_out_of_range_does_nothing(self, mocker):
        """Test set_frame with invalid index does not change frame."""
        canvas, _ = _make_canvas(mocker)
        original_frame = canvas.current_frame
        canvas.set_frame(99)  # Out of range
        assert canvas.current_frame == original_frame

    def test_set_frame_negative_index_does_nothing(self, mocker):
        """Test set_frame with negative index does not change frame."""
        canvas, _ = _make_canvas(mocker)
        original_frame = canvas.current_frame
        canvas.set_frame(-1)  # Negative
        assert canvas.current_frame == original_frame

    def test_set_frame_marks_dirty(self, mocker):
        """Test set_frame marks canvas as dirty."""
        canvas, _ = _make_canvas(mocker)
        canvas.dirty = 0
        canvas.set_frame(1)
        assert canvas.dirty == 1

    def test_set_frame_updates_canvas_interface(self, mocker):
        """Test set_frame updates the canvas interface frame."""
        canvas, _ = _make_canvas(mocker)
        canvas.set_frame(2)
        _animation_name, frame_index = canvas.canvas_interface.get_current_frame()
        assert frame_index == 2


class TestNextFrame:
    """Test next_frame method."""

    def test_next_frame_increments(self, mocker):
        """Test next_frame moves to the next frame."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.current_frame = 0
        canvas.next_frame()
        assert canvas.current_frame == 1

    def test_next_frame_wraps_around(self, mocker):
        """Test next_frame wraps to frame 0 at the end."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.current_frame = 2
        canvas.next_frame()
        assert canvas.current_frame == 0


class TestPreviousFrame:
    """Test previous_frame method."""

    def test_previous_frame_decrements(self, mocker):
        """Test previous_frame moves to the previous frame."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.current_frame = 2
        canvas.previous_frame()
        assert canvas.current_frame == 1

    def test_previous_frame_wraps_around(self, mocker):
        """Test previous_frame wraps to last frame from frame 0."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.current_frame = 0
        canvas.previous_frame()
        assert canvas.current_frame == 2


class TestNextAnimation:
    """Test next_animation method."""

    def test_next_animation_cycles(self, mocker):
        """Test next_animation moves to the next animation."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(animation_name='idle'))
        # Add a second animation
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        frame = SpriteFrame(surface)
        red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
        frame.set_pixel_data(red_rgba_pixels)
        animated_sprite.add_animation('walk', [frame])

        canvas.current_animation = 'idle'
        canvas.next_animation()
        assert canvas.current_animation == 'walk'

    def test_next_animation_wraps_around(self, mocker):
        """Test next_animation wraps from last to first animation."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(animation_name='idle'))
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        frame = SpriteFrame(surface)
        red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
        frame.set_pixel_data(red_rgba_pixels)
        animated_sprite.add_animation('walk', [frame])

        canvas.current_animation = 'walk'
        canvas.next_animation()
        assert canvas.current_animation == 'idle'

    def test_next_animation_preserves_frame(self, mocker):
        """Test next_animation preserves frame index when within bounds."""
        canvas, animated_sprite = _make_canvas(
            mocker,
            config=CanvasConfig(animation_name='idle', frame_count=3),
        )
        # Add second animation with 3 frames
        frames = []
        for _ in range(3):
            surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
            frame = SpriteFrame(surface)
            red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
            frame.set_pixel_data(red_rgba_pixels)
            frames.append(frame)
        animated_sprite.add_animation('walk', frames)

        canvas.current_frame = 2
        canvas.next_animation()
        assert canvas.current_frame == 2

    def test_next_animation_clamps_frame_to_max(self, mocker):
        """Test next_animation clamps frame index when target has fewer frames."""
        canvas, animated_sprite = _make_canvas(
            mocker,
            config=CanvasConfig(animation_name='idle', frame_count=5),
        )
        # Add a second animation with only 2 frames
        frames = []
        for _ in range(2):
            surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
            frame = SpriteFrame(surface)
            red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
            frame.set_pixel_data(red_rgba_pixels)
            frames.append(frame)
        animated_sprite.add_animation('walk', frames)

        canvas.current_frame = 4  # Frame 4 doesn't exist in 'walk'
        canvas.next_animation()
        assert canvas.current_frame == 1  # Should clamp to max_frame (len-1)


class TestPreviousAnimation:
    """Test previous_animation method."""

    def test_previous_animation_cycles(self, mocker):
        """Test previous_animation moves to the previous animation."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(animation_name='idle'))
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        frame = SpriteFrame(surface)
        red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
        frame.set_pixel_data(red_rgba_pixels)
        animated_sprite.add_animation('walk', [frame])

        canvas.current_animation = 'walk'
        canvas.previous_animation()
        assert canvas.current_animation == 'idle'

    def test_previous_animation_wraps_around(self, mocker):
        """Test previous_animation wraps from first to last animation."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(animation_name='idle'))
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        frame = SpriteFrame(surface)
        red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
        frame.set_pixel_data(red_rgba_pixels)
        animated_sprite.add_animation('walk', [frame])

        canvas.current_animation = 'idle'
        canvas.previous_animation()
        assert canvas.current_animation == 'walk'


class TestShouldTrackFrameSelection:
    """Test _should_track_frame_selection method."""

    def test_returns_false_without_parent_scene(self, mocker):
        """Test returns False when no parent_scene."""
        canvas, _ = _make_canvas(mocker)
        canvas.parent_scene = None
        assert canvas._should_track_frame_selection() is False

    def test_returns_false_while_a_sprite_loads(self, mocker):
        """A load's own frame selections are not undo steps (BUGS.md #211 item 5)."""
        canvas, _ = _make_canvas(mocker)
        canvas.parent_scene = ParentSceneStandIn()
        canvas._loading_sprite = True
        assert canvas._should_track_frame_selection() is False

    def test_returns_false_when_applying_undo_redo(self, mocker):
        """Test returns False when applying_undo_redo is True."""
        canvas, _ = _make_canvas(mocker)
        parent = mocker.Mock()
        parent.undo_redo_manager = mocker.Mock()
        parent.applying_undo_redo = True
        parent.selection_recording_paused = False
        canvas.parent_scene = parent
        assert canvas._should_track_frame_selection() is False

    def test_returns_false_while_the_editor_pauses_selection_recording(self, mocker):
        """An action that selects as part of itself (BitmapEditorScene.selection_not_recorded)."""
        canvas, _ = _make_canvas(mocker)
        parent = mocker.Mock()
        parent.undo_redo_manager = mocker.Mock()
        parent.applying_undo_redo = False
        parent.selection_recording_paused = True
        canvas.parent_scene = parent
        assert canvas._should_track_frame_selection() is False

    def test_returns_true_when_all_conditions_met(self, mocker):
        """Test returns True when parent has undo manager and recording is not paused."""
        canvas, _ = _make_canvas(mocker)
        parent = mocker.Mock()
        parent.undo_redo_manager = mocker.Mock()
        parent.applying_undo_redo = False
        parent.selection_recording_paused = False
        canvas.parent_scene = parent
        assert canvas._should_track_frame_selection() is True


class TestGetCurrentFramePixels:
    """Test _get_current_frame_pixels method."""

    def test_returns_rgba_pixels_from_frame(self, mocker):
        """Test returns RGBA pixel data from current frame."""
        canvas, _ = _make_canvas(mocker)
        pixels = canvas._get_current_frame_pixels()
        assert len(pixels) == PIXEL_COUNT
        # All pixels should be RGBA (4 components)
        for pixel in pixels:
            assert len(pixel) == 4

    def test_converts_rgb_to_rgba(self, mocker):
        """Test RGB pixels are converted to RGBA with full opacity."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(frame_count=1))
        # Set frame pixels as RGB
        frame = animated_sprite.animation_data['idle'][0]
        red_rgb_pixels = cast('list[tuple[int, ...]]', [RED_RGB] * PIXEL_COUNT)
        frame.set_pixel_data(red_rgb_pixels)
        canvas.current_frame = 0

        pixels = canvas._get_current_frame_pixels()
        for pixel in pixels:
            assert len(pixel) == 4
            assert pixel[3] == 255  # Full opacity

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', "Animation 'idle' or frame 0 not found"
    )
    def test_fallback_to_canvas_pixels(self, mocker):
        """Test falls back to canvas pixels when no animated sprite data."""
        canvas, _ = _make_canvas(mocker)
        # Remove animations to trigger fallback
        canvas.animated_sprite.animation_data = {}
        canvas.pixels = [BLUE_RGBA] * PIXEL_COUNT

        pixels = canvas._get_current_frame_pixels()
        assert len(pixels) == PIXEL_COUNT

    def test_returns_correct_frame_data(self, mocker):
        """Test returns data from the correct frame index."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        # Set frame 1 with a distinct color
        frame = animated_sprite.animation_data['idle'][1]
        green_rgba_pixels = cast('list[tuple[int, ...]]', [GREEN_RGBA] * PIXEL_COUNT)
        frame.set_pixel_data(green_rgba_pixels)

        canvas.current_frame = 1
        pixels = canvas._get_current_frame_pixels()
        assert pixels[0] == GREEN_RGBA


def _paint_frame_pixel(animated_sprite, *, frame_index, pixel_index, color):
    """Set one pixel of a frame of the 'idle' animation."""
    frame = animated_sprite.animation_data['idle'][frame_index]
    frame_pixels = list(frame.get_pixel_data())
    frame_pixels[pixel_index] = color
    frame.set_pixel_data(frame_pixels)


def _rgb_at(surface, x, y):
    """Read the RGB colour of one surface pixel, ignoring alpha and the pixel format.

    Returns:
        tuple[int, int, int]: The red, green and blue components.

    """
    return tuple(surface.get_at((x, y)))[:3]


FRAME_ZERO_RGB = (0, 0, 0)  # _make_animated_sprite_with_frames colours frame 0 black


class TestForceRedraw:
    """Test force_redraw method."""

    def test_force_redraw_updates_image(self, mocker):
        """force_redraw draws the current frame's pixels into the canvas image."""
        canvas, animated_sprite = _make_canvas(mocker)
        _paint_frame_pixel(animated_sprite, frame_index=0, pixel_index=0, color=RED_RGBA)

        canvas.force_redraw()

        # 16x16 cells: pixel 0 is red, pixel 1 keeps frame 0's black, cell borders are grey
        assert canvas.image.get_size() == (CANVAS_SIZE * PIXEL_WIDTH, CANVAS_SIZE * PIXEL_HEIGHT)
        assert _rgb_at(canvas.image, 8, 8) == RED_RGB
        assert _rgb_at(canvas.image, 24, 8) == FRAME_ZERO_RGB
        assert _rgb_at(canvas.image, 0, 0) == (64, 64, 64)

    def test_force_redraw_uses_renderer(self, mocker):
        """force_redraw replaces the canvas image with the surface its renderer draws."""
        canvas, _ = _make_canvas(mocker)
        canvas.image = pygame.Surface((1, 1))

        canvas.force_redraw()

        assert canvas.image.get_size() == (CANVAS_SIZE * PIXEL_WIDTH, CANVAS_SIZE * PIXEL_HEIGHT)
        assert _rgb_at(canvas.image, 8, 8) == FRAME_ZERO_RGB

    def test_force_redraw_shows_the_current_frame(self, mocker):
        """After selecting another frame, force_redraw draws that frame's colours."""
        canvas, _ = _make_canvas(mocker)
        canvas.show_frame('idle', 1)

        canvas.force_redraw()

        # _make_animated_sprite_with_frames colours frame 1 (50, 30, 20)
        assert _rgb_at(canvas.image, 8, 8) == (50, 30, 20)

    @pytest.mark.parametrize(('dirty_before', 'dirty_after'), [(0, 1), (1, 1), (2, 2)])
    def test_force_redraw_marks_the_canvas_to_be_drawn(self, mocker, dirty_before, dirty_after):
        """A repaint is marked dirty, so the display draws it; "always dirty" (2) stays as it is."""
        canvas, _ = _make_canvas(mocker)
        canvas.dirty = dirty_before

        canvas.force_redraw()

        assert canvas.dirty == dirty_after


class TestUpdate:
    """Test update method."""

    def test_update_redraws_when_dirty(self, mocker):
        """A dirty canvas redraws on update, so a changed frame pixel shows."""
        canvas, animated_sprite = _make_canvas(mocker)
        _paint_frame_pixel(animated_sprite, frame_index=0, pixel_index=5, color=RED_RGBA)
        canvas.dirty = 1

        canvas.update()

        # Pixel 5 is cell (1, 1): x/y 16..31
        assert _rgb_at(canvas.image, 24, 24) == RED_RGB

    def test_update_leaves_the_new_picture_marked_for_the_group(self, mocker):
        """Update rebuilds the picture and leaves it dirty: the group draws it, then clears it.

        Clearing the mark in update kept the old picture on screen; every scene marking every
        sprite dirty each frame hid it (fix/static-sprites-full-screen-update).
        """
        canvas, _ = _make_canvas(mocker)
        group = pygame.sprite.LayeredDirty(canvas)
        canvas.dirty = 1
        canvas.update()
        assert canvas.dirty == 1

        group.draw(pygame.Surface((canvas.rect.right + 1, canvas.rect.bottom + 1)))
        group.draw(pygame.Surface((canvas.rect.right + 1, canvas.rect.bottom + 1)))

        assert canvas.dirty == 0

    def test_update_does_nothing_when_clean(self, mocker):
        """A clean canvas keeps its image on update, even when the frame changed."""
        canvas, animated_sprite = _make_canvas(mocker)
        canvas.dirty = 1
        canvas.update()
        image_before = canvas.image
        _paint_frame_pixel(animated_sprite, frame_index=0, pixel_index=5, color=RED_RGBA)
        canvas.dirty = 0

        canvas.update()

        assert canvas.image is image_before
        assert _rgb_at(canvas.image, 24, 24) == FRAME_ZERO_RGB


class TestShowFrame:
    """Test show_frame method."""

    def test_show_frame_updates_current_animation(self, mocker):
        """Test show_frame sets current_animation."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(animation_name='idle', frame_count=3))
        canvas.show_frame('idle', 2)
        assert canvas.current_animation == 'idle'
        assert canvas.current_frame == 2

    def test_show_frame_marks_dirty(self, mocker):
        """Test show_frame marks canvas as dirty."""
        canvas, _ = _make_canvas(mocker)
        canvas.dirty = 0
        canvas.show_frame('idle', 1)
        assert canvas.dirty == 1

    def test_show_frame_invalid_animation_does_nothing(self, mocker):
        """Test show_frame with invalid animation name preserves state."""
        canvas, _ = _make_canvas(mocker)
        original_animation = canvas.current_animation
        original_frame = canvas.current_frame
        canvas.show_frame('nonexistent', 0)
        assert canvas.current_animation == original_animation
        assert canvas.current_frame == original_frame


class TestHandleKeyboardEvent:
    """Test handle_keyboard_event method."""

    def test_left_arrow_calls_previous_frame(self, mocker):
        """Test LEFT arrow key calls previous_frame."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.current_frame = 1
        canvas.handle_keyboard_event(pygame.K_LEFT)
        assert canvas.current_frame == 0

    def test_right_arrow_calls_next_frame(self, mocker):
        """Test RIGHT arrow key calls next_frame."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.current_frame = 0
        canvas.handle_keyboard_event(pygame.K_RIGHT)
        assert canvas.current_frame == 1

    def test_number_key_sets_frame(self, mocker):
        """Test number key sets frame directly."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        canvas.handle_keyboard_event(pygame.K_2)
        assert canvas.current_frame == 2

    def test_space_toggles_play_pause(self, mocker):
        """Test SPACE key toggles play/pause."""
        canvas, animated_sprite = _make_canvas(mocker)
        animated_sprite._is_playing = False
        canvas.handle_keyboard_event(pygame.K_SPACE)
        assert animated_sprite.is_playing is True

    def test_space_pauses_playing_animation(self, mocker):
        """Test SPACE key pauses a playing animation."""
        canvas, animated_sprite = _make_canvas(mocker)
        animated_sprite.play()
        assert animated_sprite.is_playing is True
        canvas.handle_keyboard_event(pygame.K_SPACE)
        assert animated_sprite.is_playing is False


class TestIsSingleFrameAnimation:
    """Test _is_single_frame_animation method."""

    def test_single_frame_returns_true(self, mocker):
        """Test returns True for single animation with single frame."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=1))
        assert canvas._is_single_frame_animation() is True

    def test_multiple_frames_returns_false(self, mocker):
        """Test returns False for animation with multiple frames."""
        canvas, _ = _make_canvas(mocker, config=CanvasConfig(frame_count=3))
        assert canvas._is_single_frame_animation() is False

    def test_multiple_animations_returns_false(self, mocker):
        """Test returns False when there are multiple animations."""
        canvas, animated_sprite = _make_canvas(mocker, config=CanvasConfig(frame_count=1))
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        frame = SpriteFrame(surface)
        red_rgba_pixels = cast('list[tuple[int, ...]]', [RED_RGBA] * PIXEL_COUNT)
        frame.set_pixel_data(red_rgba_pixels)
        animated_sprite.add_animation('walk', [frame])
        assert canvas._is_single_frame_animation() is False

    def test_a_sprite_without_animations_returns_false(self, mocker):
        """A sprite with no animations is not a single frame."""
        canvas, _ = _make_canvas(mocker)
        canvas.animated_sprite = AnimatedSprite()
        assert canvas._is_single_frame_animation() is False


class TestGetCanvasAccessors:
    """Test get_canvas_interface, get_sprite_serializer, get_canvas_renderer."""

    def test_get_canvas_interface(self, mocker):
        """Test get_canvas_interface returns AnimatedCanvasInterface."""
        canvas, _ = _make_canvas(mocker)
        interface = canvas.get_canvas_interface()
        assert isinstance(interface, AnimatedCanvasInterface)

    def test_get_sprite_serializer(self, mocker):
        """Test get_sprite_serializer returns AnimatedSpriteSerializer."""
        canvas, _ = _make_canvas(mocker)
        serializer = canvas.get_sprite_serializer()
        assert isinstance(serializer, AnimatedSpriteSerializer)

    def test_get_canvas_renderer(self, mocker):
        """Test get_canvas_renderer returns AnimatedCanvasRenderer."""
        canvas, _ = _make_canvas(mocker)
        renderer = canvas.get_canvas_renderer()
        assert isinstance(renderer, AnimatedCanvasRenderer)


class TestOnPixelUpdateEvent:
    """Test on_pixel_update_event method."""

    def test_pixel_update_modifies_pixel(self, mocker):
        """Test on_pixel_update_event updates the pixel at the given index."""
        canvas, _ = _make_canvas(mocker)
        trigger = MockTrigger(pixel_number=5, pixel_color=RED_RGBA)

        canvas.on_pixel_update_event(MockPixelEvent(), trigger)
        assert canvas.pixels[5] == RED_RGBA
        assert canvas.dirty == 1

    def test_pixel_update_tells_the_editors_film_strips(self, mocker):
        """A pixel the canvas interface painted reaches the film strips through the editor."""
        canvas, _ = _make_canvas(mocker)
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.on_pixel_update_event(
            MockPixelEvent(), MockTrigger(pixel_number=0, pixel_color=RED_RGBA)
        )

        assert parent_scene.film_strip_coordinator.names()[0] == 'pixel_update'


class TestUpdateAnimation:
    """Test update_animation method."""

    def test_update_animation_delegates_to_sprite(self, mocker):
        """Test update_animation calls animated_sprite.update with dt."""
        canvas, animated_sprite = _make_canvas(mocker)
        mocker.patch.object(animated_sprite, 'update')
        canvas.update_animation(0.016)
        animated_sprite.update.assert_called_once_with(0.016)


def _frame_without_a_pixel_list(*, width=4, height=1, color=BLACK_RGBA):
    """The shared frame built from a surface alone, with this file's small defaults.

    Returns:
        SpriteFrame: The frame, every pixel ``color``.

    """
    frame = make_frame_without_a_pixel_list(width=width, height=height, color=color)
    assert frame.pixels == []
    return frame


class TestAPixelWrittenDuringADragForgetsItsFramesSurfaces:
    """The surfaces cached for the dragged frame show its old pixels: they go, others stay.

    The cache is keyed by frame (AnimatedSprite.forget_frame_surfaces), not by the canvas's
    '<animation>_<frame>' place.
    """

    def test_the_drag_frames_surfaces_are_forgotten_mirror_included(self, mocker):
        canvas, animated_sprite = _make_canvas(mocker)
        drag_frame = _frame_without_a_pixel_list()
        canvas._drag_frame = drag_frame
        animated_sprite._surface_cache[drag_frame] = pygame.Surface((4, 4))
        animated_sprite._surface_cache[drag_frame, MIRRORED_CACHE_KEY] = pygame.Surface((4, 4))

        canvas._update_drag_frame_pixel(1, (255, 0, 0, 255))

        assert drag_frame not in animated_sprite._surface_cache
        assert (drag_frame, MIRRORED_CACHE_KEY) not in animated_sprite._surface_cache

    def test_other_frames_surfaces_are_kept(self, mocker):
        canvas, animated_sprite = _make_canvas(mocker)
        canvas._drag_frame = _frame_without_a_pixel_list()
        other_frame = _frame_without_a_pixel_list()
        animated_sprite._surface_cache[other_frame] = pygame.Surface((4, 4))

        canvas._update_drag_frame_pixel(1, (255, 0, 0, 255))

        assert other_frame in animated_sprite._surface_cache


class TestCleanupDragState:
    """Test _cleanup_drag_state method."""

    def test_cleanup_clears_drag_active(self, mocker):
        """Test _cleanup_drag_state sets _drag_active to False."""
        canvas, _ = _make_canvas(mocker)
        canvas._drag_active = True
        canvas._drag_pixels = {(0, 0): (0, 0, RED_RGBA, BLUE_RGBA)}
        canvas._cleanup_drag_state()
        assert canvas._drag_active is False

    def test_cleanup_clears_drag_pixels(self, mocker):
        """Test _cleanup_drag_state clears _drag_pixels dict."""
        canvas, _ = _make_canvas(mocker)
        canvas._drag_active = True
        canvas._drag_pixels = {(0, 0): (0, 0, RED_RGBA, BLUE_RGBA)}
        canvas._cleanup_drag_state()
        assert canvas._drag_pixels == {}

    def test_cleanup_drops_a_pending_frame_rebuild(self, mocker):
        """Ending a drag leaves no rebuild pending: the button-up flush has rebuilt the frame."""
        canvas, _ = _make_canvas(mocker)
        canvas._drag_active = True
        canvas._drag_pixels = {}
        canvas._drag_frame_painted = True
        canvas._cleanup_drag_state()
        assert canvas._drag_frame_painted is False


class TestGetCanvasSurface:
    """Test get_canvas_surface method."""

    def test_returns_surface_of_correct_size(self, mocker):
        """Test get_canvas_surface returns surface with canvas dimensions."""
        canvas, _ = _make_canvas(mocker)
        surface = canvas.get_canvas_surface()
        assert surface.get_width() == CANVAS_SIZE
        assert surface.get_height() == CANVAS_SIZE

    def test_only_alpha_zero_pixels_are_transparent(self, mocker):
        """The film strip's surface hides the key only: opaque magenta is a color (version 2)."""
        canvas, _ = _make_canvas(mocker)
        canvas.pixels = [TRANSPARENCY_KEY_COLOR] * PIXEL_COUNT
        canvas.pixels[1] = RED_RGBA
        canvas.pixels[2] = MAGENTA_RGBA
        surface = canvas.get_canvas_surface()
        assert surface.get_width() == CANVAS_SIZE
        assert surface.get_at((0, 0)).a == 0
        assert tuple(surface.get_at((1, 0))) == RED_RGBA
        assert tuple(surface.get_at((2, 0))) == MAGENTA_RGBA


class TestHoverTracking:
    """Test hover-related initialization."""

    def test_hovered_pixel_starts_none(self, mocker):
        """Test hovered_pixel is initialized to None."""
        canvas, _ = _make_canvas(mocker)
        assert canvas.hovered_pixel is None

    def test_is_hovered_starts_false(self, mocker):
        """Test is_hovered is initialized to False."""
        canvas, _ = _make_canvas(mocker)
        assert canvas.is_hovered is False


class TestBuildSurfaceFromCanvasPixels:
    """Test _build_surface_from_canvas_pixels method."""

    def test_builds_surface_with_correct_dimensions(self, mocker):
        """Test surface has correct dimensions."""
        canvas, _ = _make_canvas(mocker)
        surface = canvas._build_surface_from_canvas_pixels()
        assert surface.get_width() == CANVAS_SIZE
        assert surface.get_height() == CANVAS_SIZE

    def test_non_magenta_pixels_preserved(self, mocker):
        """Test non-magenta pixels are preserved in the surface."""
        canvas, _ = _make_canvas(mocker)
        canvas.pixels = [RED_RGBA] * PIXEL_COUNT
        surface = canvas._build_surface_from_canvas_pixels()
        pixel_color = surface.get_at((0, 0))
        assert pixel_color[0] == 255  # Red
        assert pixel_color[1] == 0
        assert pixel_color[2] == 0

    def test_magenta_pixels_stay_opaque(self, mocker):
        """Test magenta pixels remain opaque in built surface (unlike get_canvas_surface)."""
        canvas, _ = _make_canvas(mocker)
        canvas.pixels = [MAGENTA_RGBA] * PIXEL_COUNT
        surface = canvas._build_surface_from_canvas_pixels()
        pixel_color = surface.get_at((0, 0))
        assert pixel_color[3] == 255  # Opaque magenta


CANVAS_PIXEL_LISTS = {
    'rgba': [(1, 2, 3, 255), (4, 5, 6, 128), (7, 8, 9, 0), (255, 0, 255, 255)] * 4,
    'rgb': [(1, 2, 3), (4, 5, 6), (7, 8, 9), (255, 0, 255)] * 4,
    'mixed': [(1, 2, 3), (4, 5, 6, 77), (7, 8, 9, 0), (255, 0, 255)] * 4,
    'short-list': [(1, 2, 3, 255), (4, 5, 6, 128), (7, 8, 9)] * 3,
    'empty-list': [],
    'long-list': [(1, 2, 3, 255)] * (PIXEL_COUNT + 5),
}


@pytest.mark.parametrize('case_name', list(CANVAS_PIXEL_LISTS))
class TestCanvasSurfacesMatchThePerPixelLoops:
    """Both canvas surface builders write in one array write what their set_at loops wrote."""

    def test_the_frame_image_is_the_per_pixel_surface(self, mocker, case_name):
        """_build_surface_from_canvas_pixels: size, flags and every pixel."""
        canvas, _ = _make_canvas(mocker)
        canvas.pixels = list(CANVAS_PIXEL_LISTS[case_name])

        built = canvas._build_surface_from_canvas_pixels()
        reference = canvas_surface_pixel_by_pixel(CANVAS_SIZE, CANVAS_SIZE, canvas.pixels)

        assert surface_identity(built) == surface_identity(reference)

    def test_the_film_strip_surface_is_the_per_pixel_surface(self, mocker, case_name):
        """get_canvas_surface: size, flags and every pixel."""
        canvas, _ = _make_canvas(mocker)
        canvas.pixels = list(CANVAS_PIXEL_LISTS[case_name])

        built = canvas.get_canvas_surface()
        reference = canvas_surface_pixel_by_pixel(CANVAS_SIZE, CANVAS_SIZE, canvas.pixels)

        assert surface_identity(built) == surface_identity(reference)


@pytest.mark.parametrize(
    'builder_name', ['_build_surface_from_canvas_pixels', 'get_canvas_surface']
)
def test_a_canvas_surface_is_written_without_a_call_per_pixel(mocker, builder_name):
    """The canvas's surfaces take their pixels in one array write: no set_at at all."""
    canvas, _ = _make_canvas(mocker)
    canvas.pixels = [RED_RGBA] * PIXEL_COUNT
    mocker.patch.object(pygame, 'Surface', CountingSurface)

    surface = getattr(canvas, builder_name)()

    assert isinstance(surface, CountingSurface)
    assert surface.set_at_calls == 0
    assert tuple(surface.get_at((3, 3))) == RED_RGBA


# ---------------------------------------------------------------------------
# Behaviour of the real canvas (no pygame mocks)
# ---------------------------------------------------------------------------

STATIC_SPRITE_TOML = """[sprite]
name = "dot"
description = "A tiny red dot"
pixels = \"\"\"
#.
.#
\"\"\"

[colors."#"]
red = 255
green = 0
blue = 0

[colors."."]
red = 0
green = 0
blue = 255
"""

ANIMATED_SPRITE_TOML = """[sprite]
name = "blinker"

[[animation]]
namespace = "blink"
frame_interval = 0.5
loop = true

[[animation.frame]]
namespace = "blink"
frame_index = 0
pixels = \"\"\"
##
##
\"\"\"

[[animation.frame]]
namespace = "blink"
frame_index = 1
pixels = \"\"\"
..
..
\"\"\"

[colors."#"]
red = 255
green = 0
blue = 0

[colors."."]
red = 0
green = 0
blue = 255
"""


class RecordingFilmStripCoordinator:
    """Film strip coordinator stand-in that records the notifications it receives."""

    def __init__(self) -> None:
        """Start with no notifications."""
        self.notifications: list[tuple[str, tuple[object, ...]]] = []

    def update_film_strips_for_frame(self, animation: str, frame: int) -> None:
        """Record a frame change notification."""
        self.notifications.append(('update_film_strips_for_frame', (animation, frame)))

    def switch_to_film_strip(self, animation: str, frame: int) -> None:
        """Record a film strip switch."""
        self.notifications.append(('switch_to_film_strip', (animation, frame)))

    def update_film_strips_for_pixel_update(self) -> None:
        """Record a pixel update notification."""
        self.notifications.append(('pixel_update', ()))

    def update_film_strips_for_animated_sprite_update(self) -> None:
        """Record an animated sprite update notification."""
        self.notifications.append(('animated_sprite_update', ()))

    def on_file_opened(self, sprite: AnimatedSprite) -> None:
        """Record a file opened notification (the canvas's load reports through it)."""
        self.notifications.append(('on_file_opened', (sprite,)))

    def names(self) -> list[str]:
        """Return the names of the notifications received, in order.

        Returns:
            The notification names.

        """
        return [name for name, _arguments in self.notifications]


class FrameSelectionRecorder:
    """Film strip operation tracker stand-in that records frame selections."""

    def __init__(self) -> None:
        """Start with no selections."""
        self.selections: list[tuple[str, int]] = []

    def add_frame_selection(self, animation: str, frame: int) -> None:
        """Record a frame selection."""
        self.selections.append((animation, frame))


class UndoFrameRecorder:
    """Undo/redo manager stand-in that records the current frame it is told about."""

    def __init__(self) -> None:
        """Start with no current frame."""
        self.current_frames: list[tuple[str, int]] = []

    def set_current_frame(self, animation: str, frame: int) -> None:
        """Record the current frame."""
        self.current_frames.append((animation, frame))


class ParentSceneStandIn:
    """The parts of BitmapEditorScene the canvas talks to."""

    def __init__(self) -> None:
        """Create the recording collaborators."""
        self.film_strip_coordinator = RecordingFilmStripCoordinator()
        self.film_strip_operation_tracker = FrameSelectionRecorder()
        self.undo_redo_manager = UndoFrameRecorder()
        self.debug_text = type('DebugText', (), {'text': ''})()
        # This stand-in is an editor whose replace guard is open (the canvas's own tests load
        # freely); the refusal outside the guard is tested with the real editor
        self.content_replacement_is_open = True
        self.ai_sprite_position_updates = 0
        self.new_undo_histories = 0
        # How many times the canvas said its sprite is now as saved (a save that worked, a load)
        self.contents_remembered_as_saved = 0
        self.selection_recording_paused = False
        # True while an undo or redo is applied (BitmapEditorScene.applying_undo_redo)
        self.applying_undo_redo = False
        # The editor's pending pixel changes and how many times they were submitted
        self.current_pixel_changes_dict: dict[tuple[int, int], tuple[object, ...]] = {}
        self.pixel_change_submits = 0
        # No controller drag is going on (the editor's controller handler, as the canvas reads
        # it)
        self.controller_handler = type('ControllerHandler', (), {'controller_drags': {}})()
        # The submits on a given frame: its animation, its index, and the changes submitted
        self.frame_submits: list[tuple[str, int, dict[tuple[int, int], tuple[object, ...]]]] = []

    def submit_pixel_changes_if_ready(self) -> None:
        """Count a submit of the pending pixel changes (the editor makes them an undo step)."""
        self.pixel_change_submits += 1

    def submit_pixel_changes_for_frame(self, *, animation: str, frame: int) -> None:
        """Note a submit of the pending changes on a given frame; take them, as the editor does."""
        self.frame_submits.append((animation, frame, dict(self.current_pixel_changes_dict)))
        self.current_pixel_changes_dict.clear()

    def update_ai_sprite_position(self) -> None:
        """Count AI sprite position updates."""
        self.ai_sprite_position_updates += 1

    def start_new_undo_history(self) -> None:
        """Count the new undo histories started (each load starts one)."""
        self.new_undo_histories += 1

    def remember_content_as_saved(self) -> None:
        """Count the times the canvas said its sprite is as saved (the editor's quit prompt)."""
        self.contents_remembered_as_saved += 1


def _make_real_canvas(frame_count=3, animation_name='idle'):
    """Create a canvas on a real (unmocked) animated sprite.

    Args:
        frame_count: Number of frames in the animation.
        animation_name: Name of the animation.

    Returns:
        A tuple of (AnimatedCanvasSprite, AnimatedSprite).

    """
    animated_sprite = _make_animated_sprite_with_frames(
        animation_name=animation_name,
        frame_count=frame_count,
    )
    canvas = AnimatedCanvasSprite(
        animated_sprite=animated_sprite,
        name='Real Canvas',
        x=10,
        y=20,
        pixels_across=CANVAS_SIZE,
        pixels_tall=CANVAS_SIZE,
        pixel_width=PIXEL_WIDTH,
        pixel_height=PIXEL_HEIGHT,
    )
    return canvas, animated_sprite


def _place_off_the_canvas(editor):
    """A screen position on no sprite and outside the film strips' area, below the canvas.

    A press there starts no film strip drag and reaches no sprite, so a drag begun there goes
    to the canvas only where it crosses it (BitmapEditorScene.on_left_mouse_drag_event).

    Returns:
        tuple[int, int]: The position.

    """
    scene = editor.scene
    canvas = scene.canvas
    return next(
        (x, y)
        for y in range(canvas.rect.bottom + 4, scene.screen_height, 3)
        for x in range(4, canvas.rect.right, 3)
        if not scene.sprites_at_position(pos=(x, y))
        and not scene.film_strip_coordinator.is_mouse_in_film_strip_area((x, y))
    )


def _held_motion(position):
    """A mouse motion to a screen position with the left button held (one frame's drag).

    Returns:
        pygame.event.Event: The motion.

    """
    return pygame.event.Event(pygame.MOUSEMOTION, pos=position, rel=(1, 0), buttons=(1, 0, 0))


def _inside_pixel(canvas, *, pixel_x, pixel_y, offset):
    """The screen position ``offset`` screen pixels into a canvas pixel's cell.

    Returns:
        tuple[int, int]: The position.

    """
    return (
        canvas.rect.x + pixel_x * canvas.pixel_width + offset,
        canvas.rect.y + pixel_y * canvas.pixel_height + offset,
    )


class TestNavigationWithParentScene:
    """Test that frame and animation navigation keeps the parent scene informed."""

    def test_show_frame_reports_selection_and_film_strip_update(self):
        """Showing a frame records the selection for undo and updates the film strips."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.show_frame('idle', 2)

        assert canvas.current_frame == 2
        assert parent_scene.film_strip_operation_tracker.selections == [('idle', 2)]
        assert parent_scene.film_strip_coordinator.names() == [
            'update_film_strips_for_frame',
            'update_film_strips_for_frame',
        ]

    def test_show_frame_while_applying_undo_is_not_recorded(self):
        """Frame changes made by an undo are not recorded as new selections."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        parent_scene.applying_undo_redo = True
        canvas.parent_scene = parent_scene

        canvas.show_frame('idle', 1)

        assert parent_scene.film_strip_operation_tracker.selections == []

    def test_show_frame_of_another_animation_switches_the_sprite(self):
        """Showing a frame of a different animation switches the sprite's animation."""
        canvas, animated_sprite = _make_real_canvas()
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        animated_sprite.add_animation('walk', [SpriteFrame(surface)])

        canvas.show_frame('walk', 0)

        assert animated_sprite.current_animation == 'walk'
        assert canvas.current_animation == 'walk'

    def test_show_frame_shows_the_pixels_of_a_frame_without_a_pixel_list(self):
        """A frame built from a surface alone shows its image's pixels."""
        canvas, animated_sprite = _make_real_canvas()
        animated_sprite.animation_data['idle'][1] = _frame_without_a_pixel_list(
            width=CANVAS_SIZE, height=CANVAS_SIZE, color=GREEN_RGBA
        )

        canvas.show_frame('idle', 1)

        assert canvas.pixels == [GREEN_RGBA] * PIXEL_COUNT

    def test_next_and_previous_frame_switch_film_strips(self):
        """Stepping frames tells the parent scene which film strip frame to select."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.next_frame()
        canvas.previous_frame()

        switches = [
            arguments
            for name, arguments in parent_scene.film_strip_coordinator.notifications
            if name == 'switch_to_film_strip'
        ]
        assert switches == [('idle', 1), ('idle', 0)]

    def test_next_and_previous_animation_switch_film_strips(self):
        """Changing animation tells the parent scene to switch film strips."""
        canvas, animated_sprite = _make_real_canvas()
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        animated_sprite.add_animation('walk', [SpriteFrame(surface)])
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.next_animation()
        canvas.previous_animation()

        switches = [
            arguments
            for name, arguments in parent_scene.film_strip_coordinator.notifications
            if name == 'switch_to_film_strip'
        ]
        assert switches == [('walk', 0), ('idle', 0)]

    def test_animation_steps_skip_an_animation_with_no_frames(self):
        """next/previous_animation step over an animation with no frames (BUGS.md #138.6)."""
        canvas, animated_sprite = _make_real_canvas()
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        animated_sprite.animation_data['empty'] = []
        animated_sprite.add_animation('walk', [SpriteFrame(surface)])
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.next_animation()
        assert canvas.current_animation == 'walk'
        canvas.previous_animation()
        assert canvas.current_animation == 'idle'

        switches = [
            arguments
            for name, arguments in parent_scene.film_strip_coordinator.notifications
            if name == 'switch_to_film_strip'
        ]
        assert switches == [('walk', 0), ('idle', 0)]

    def test_set_frame_tells_the_undo_manager_and_resumes_playback(self):
        """Selecting a frame while playing updates the undo manager and keeps playing."""
        canvas, animated_sprite = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        animated_sprite.play()

        canvas.set_frame(2)

        assert parent_scene.undo_redo_manager.current_frames == [('idle', 2)]
        assert animated_sprite.is_playing
        assert canvas._manual_frame_selected is False


class TestKeyboardShortcuts:
    """Test handle_keyboard_event key bindings."""

    def test_space_toggles_playback(self):
        """Space pauses a playing animation and plays a paused one."""
        canvas, animated_sprite = _make_real_canvas()
        animated_sprite.play()

        canvas.handle_keyboard_event(pygame.K_SPACE)
        assert not animated_sprite.is_playing

        canvas.handle_keyboard_event(pygame.K_SPACE)
        assert animated_sprite.is_playing

    def test_number_key_selects_that_frame(self):
        """A number key selects the frame with that index."""
        canvas, _ = _make_real_canvas()

        canvas.handle_keyboard_event(pygame.K_2)

        assert canvas.current_frame == 2

    def test_up_and_down_change_animation(self):
        """Up and down arrows move between animations."""
        canvas, animated_sprite = _make_real_canvas()
        surface = pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))
        animated_sprite.add_animation('walk', [SpriteFrame(surface)])

        canvas.handle_keyboard_event(pygame.K_DOWN)
        assert canvas.current_animation == 'walk'

        canvas.handle_keyboard_event(pygame.K_UP)
        assert canvas.current_animation == 'idle'

    def test_unbound_key_changes_nothing(self):
        """A key with no binding leaves the frame and animation alone."""
        canvas, _ = _make_real_canvas()

        canvas.handle_keyboard_event(pygame.K_q)

        assert (canvas.current_animation, canvas.current_frame) == ('idle', 0)


class TestFromFile:
    """Test AnimatedCanvasSprite.from_file."""

    def test_loads_an_animated_sprite_file(self, tmp_path):
        """A TOML animation file becomes a canvas on its first frame."""
        sprite_path = tmp_path / 'blinker.toml'
        sprite_path.write_text(ANIMATED_SPRITE_TOML)

        canvas = AnimatedCanvasSprite.from_file(
            str(sprite_path),
            pixels_across=2,
            pixels_tall=2,
            pixel_width=8,
            pixel_height=8,
        )

        assert canvas.current_animation == 'blink'
        assert canvas.rect.size == (16, 16)

    def test_the_editor_edits_a_copy_of_a_sprite_a_game_loaded(self, tmp_path):
        """A game's sprite of the same file keeps sharing, unchanged, while the editor draws.

        Sprites loaded from one text share its frames (glitchygames/sprites/compiled_sprites.py);
        the editor's drag writes its pixels in place, and its mouse-up rebuilds the frame's
        surface from them: both must reach the editor's own copies only. The pixel drawn is
        green on a red pixel, so a write into the shared surface shows.
        """
        sprite_path = tmp_path / 'blinker.toml'
        sprite_path.write_text(ANIMATED_SPRITE_TOML)
        game_sprite = AnimatedSprite(str(sprite_path))
        game_frame = game_sprite.animation_data['blink'][0]
        game_bytes = pygame.image.tobytes(game_frame.read_only_image, 'RGBA')
        game_pixels = list(game_frame.read_only_pixels)
        canvas = AnimatedCanvasSprite.from_file(
            str(sprite_path),
            pixels_across=2,
            pixels_tall=2,
            pixel_width=8,
            pixel_height=8,
        )
        assert game_frame.read_only_image.get_at((0, 0))[:3] != GREEN_RGBA[:3]

        canvas._cache_drag_frame()
        canvas._update_drag_frame_pixel(0, GREEN_RGBA)
        canvas._cleanup_drag_state()
        canvas._sync_all_frames_pixel_data()

        edited = canvas.animated_sprite.animation_data['blink'][0]
        assert edited.pixels[0] == GREEN_RGBA
        assert edited.read_only_image.get_at((0, 0))[:3] == GREEN_RGBA[:3]
        assert game_frame.is_sharing
        assert list(game_frame.read_only_pixels) == game_pixels
        assert pygame.image.tobytes(game_frame.read_only_image, 'RGBA') == game_bytes
        reloaded = AnimatedSprite(str(sprite_path)).animation_data['blink'][0]
        assert pygame.image.tobytes(reloaded.read_only_image, 'RGBA') == game_bytes

    def test_a_static_sprite_file_opens_as_one_frame(self, tmp_path):
        """A static sprite file (no animation sections) loads as one frame and is not refused.

        The sprite loader always returns an AnimatedSprite, a static sprite as one frame; the
        old refusal of a loaded object without frames could not happen.
        """
        sprite_path = tmp_path / 'dot.toml'
        sprite_path.write_text(STATIC_SPRITE_TOML)

        canvas = AnimatedCanvasSprite.from_file(
            str(sprite_path), pixels_across=2, pixels_tall=2, pixel_width=8, pixel_height=8
        )

        assert [len(frames) for frames in canvas.animated_sprite.animations.values()] == [1]
        assert canvas.pixels[0][:3] == (255, 0, 0)


class TestMouseEditing:
    """Test clicking, flood fill, dragging and hovering on the canvas."""

    @pytest.mark.draws_frames
    def test_click_paints_the_pixel_under_the_mouse(self):
        """A click paints the clicked pixel with the active colour."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.choose_color(RED_RGBA[:3])

            editor.click(editor.canvas_point(x=1, y=2))

            assert canvas.pixels[2 * canvas.pixels_across + 1] == RED_RGBA
            assert canvas._manual_frame_selected is True

    def test_click_outside_the_canvas_paints_nothing(self):
        """A click outside the canvas leaves every pixel alone.

        It calls the handler itself: the editor hands a sprite only the clicks over it, so the
        sprite's own bounds check is reached no other way.
        """
        canvas, _ = _make_real_canvas()
        original_pixels = list(canvas.pixels)

        canvas.on_left_mouse_button_down_event(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(0, 0)),
        )

        assert canvas.pixels == original_pixels

    @pytest.mark.draws_frames
    def test_control_click_flood_fills_the_region(self):
        """A control-click fills every connected pixel of the clicked colour.

        Control is held as a player holds it: its key posted down, so the frame's snapshot
        holds it when the click arrives.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.choose_color(RED_RGBA[:3])
            editor.key_down(pygame.K_LCTRL)

            editor.click(editor.canvas_point(x=0, y=0))
            editor.key_up(pygame.K_LCTRL)

            assert all(
                tuple(canvas.canvas_interface.get_pixel_at(x, y)) == RED_RGBA
                for x in range(canvas.pixels_across)
                for y in range(canvas.pixels_tall)
            )

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'Flood fill coordinates out of bounds: (-1, 0)'
    )
    def test_flood_fill_out_of_bounds_and_same_colour_change_nothing(self):
        """Flood fill outside the canvas, or with the colour already there, does nothing."""
        canvas, _ = _make_real_canvas()
        current_color = tuple(canvas.canvas_interface.get_pixel_at(0, 0))
        original_pixels = list(canvas.pixels)

        canvas._flood_fill(-1, 0, RED_RGBA)
        canvas._flood_fill(0, 0, current_color)

        assert canvas.pixels == original_pixels

    @pytest.mark.draws_frames
    def test_drag_paints_pixels_and_release_writes_them_to_the_frame(self, mocker):
        """Dragging paints each pixel once and release flushes them into the frame.

        The press is off the canvas, as the stand-in canvas's was, and the four drag motions
        arrive in one frame: the frame's once-a-frame rebuild tells the film strips once. The
        release reaches the canvas only by the editor's release route for a stroke begun off the
        canvas (BUGS.md #120).
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.choose_color(RED_RGBA[:3])
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            told = mocker.spy(
                editor.scene.film_strip_coordinator, 'update_film_strips_for_pixel_update'
            )

            editor.run_frame(
                *(_held_motion(editor.canvas_point(x=pixel_x, y=0)) for pixel_x in (0, 1, 2, 2))
            )

            assert set(canvas._drag_pixels) == {(0, 0), (1, 0), (2, 0)}
            assert told.call_count == 1

            editor.mouse_up(press)

            animation = editor.scene.selected_animation
            frame_pixels = canvas.animated_sprite.animation_data[animation][0].get_pixel_data()
            assert frame_pixels[:3] == [RED_RGBA] * 3
            assert canvas._drag_active is False
            assert canvas._drag_pixels == {}
            assert canvas._drag_frame is None

    @pytest.mark.draws_frames
    def test_drag_stroke_reaches_undo(self):
        """A real click-and-drag stroke is one undo step, every pixel of it (BUGS.md #101).

        The release submitted drag pixels only when there were none, and the scene's submit
        used the click's pixel alone, so the dragged pixels never reached undo.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            original_pixels = list(canvas.pixels[:3])

            editor.drag([(0, 0), (1, 0), (2, 0)], color=RED_RGBA[:3])
            assert [tuple(pixel) for pixel in canvas.pixels[:3]] == [RED_RGBA] * 3

            editor.press_with_control(pygame.K_z)

            assert list(canvas.pixels[:3]) == original_pixels

    @pytest.mark.draws_frames
    def test_drag_outside_the_canvas_is_ignored(self):
        """Drag events outside the canvas paint nothing and start no drag."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)

            editor.run_frame(_held_motion((press[0] + 1, press[1])))

            assert not canvas._drag_active
            editor.mouse_up(press)

    @pytest.mark.draws_frames
    def test_drag_on_the_canvas_edge_outside_the_grid_is_ignored(self):
        """A drag inside the rect but outside the pixel grid paints nothing."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            canvas.rect.width += canvas.pixel_width

            editor.run_frame(_held_motion((canvas.rect.right - 1, canvas.rect.y + 1)))

            assert not canvas._drag_active
            canvas.rect.width -= canvas.pixel_width
            editor.mouse_up(press)

    @pytest.mark.draws_frames
    def test_drag_without_a_button_down_starts_its_own_drag(self):
        """A drag with no preceding button-down on the canvas still tracks its pixels.

        The button goes down off the canvas, so the canvas's own press handler never runs.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.choose_color(BLUE_RGBA[:3])
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)

            editor.run_frame(_held_motion((canvas.rect.x + 1, canvas.rect.y + 1)))

            assert canvas._drag_pixels[0, 0][3] == BLUE_RGBA
            editor.mouse_up(press)

    @pytest.mark.draws_frames
    def test_release_without_a_drag_does_nothing(self, mocker):
        """A button release with no active drag leaves the canvas untouched.

        In the running editor the frame's own drawing clears the canvas's dirty mark, so its
        repaint (``force_redraw``, what a dirty mark leads to) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            editor.settle()
            repainted = mocker.spy(canvas, 'force_redraw')

            editor.mouse_up(press)

            assert repainted.call_count == 0

    @pytest.mark.draws_frames
    def test_release_of_an_empty_drag_syncs_and_notifies(self, mocker):
        """Releasing a drag that tracked no pixels syncs the frame and tells the film strips.

        The release reaches the canvas from the engine's frame, by the editor's release route
        for a press off the canvas (BUGS.md #120); that the canvas is redrawn is read on the
        screen, as the player sees it.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            coordinator = editor.scene.film_strip_coordinator
            pixel_update = mocker.spy(coordinator, 'update_film_strips_for_pixel_update')
            sprite_update = mocker.spy(coordinator, 'update_film_strips_for_animated_sprite_update')
            frame = canvas.animated_sprite.animation_data[editor.scene.selected_animation][0]
            canvas._drag_active = True
            canvas._drag_pixels = {}
            canvas._drag_frame = frame
            # A fast-path edit changed the frame's pixel list but not yet its image
            frame.pixels[0] = GREEN_RGBA
            canvas.pixels[0] = GREEN_RGBA

            editor.mouse_up(press)

            assert tuple(frame.image.get_at((0, 0))) == GREEN_RGBA
            assert pixel_update.call_count >= 1
            assert sprite_update.call_count >= 1
            assert (
                editor.canvas_screen_rgb(x=canvas.pixel_width // 2, y=canvas.pixel_height // 2)
                == GREEN_RGBA[:3]
            )

    @pytest.mark.draws_frames
    def test_mouse_motion_tracks_hover_in_and_out(self):
        """Hovering shows the pixel under the mouse and hides the cursor until leaving."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas

            editor.move_mouse((canvas.rect.x + canvas.pixel_width + 1, canvas.rect.y + 1))
            assert canvas.is_hovered
            assert canvas.hovered_pixel == (1, 0)
            assert pygame.mouse.get_visible() is False

            canvas.rect.width += canvas.pixel_width
            editor.move_mouse((canvas.rect.right - 1, canvas.rect.y + 1))
            assert canvas.hovered_pixel is None
            canvas.rect.width -= canvas.pixel_width

            canvas.hovered_pixel = (0, 0)
            editor.move_mouse(_place_off_the_canvas(editor))
            assert not canvas.is_hovered
            assert canvas.hovered_pixel is None
            assert pygame.mouse.get_visible() is True


class TestAStrokeKeepsItsOwnFrame:
    """A stroke holds the frame it paints itself, not its place in the animation.

    Review of bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md: the
    stroke noted its frame's place, so a frame inserted at or before it moved the stroke onto
    another frame unnoticed. A stroke whose frame is not shown at its end (a frame writer that
    did not end it first) is recorded on its own frame at its place now, with a warning; if its
    frame left the sprite, it is dropped, with a warning.
    """

    @staticmethod
    def _stroke(canvas, *, moves):
        """Press on the canvas's first pixel, then drag right ``moves`` pixels along its top row.

        It calls the canvas's handlers itself: these tests need a canvas with no editor, or a
        stand-in scene that records what the stroke submits, and a frame writer that does not end
        the stroke first, which the running editor has none of (ALLOWED_HANDLER_CALLS).
        """

        def pixel_center(pixel_x: int) -> tuple[int, int]:
            return (
                canvas.rect.x + pixel_x * canvas.pixel_width + canvas.pixel_width // 2,
                canvas.rect.y + canvas.pixel_height // 2,
            )

        canvas.on_left_mouse_button_down_event(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pixel_center(0)),
        )
        for pixel_x in range(1, 1 + moves):
            canvas.on_left_mouse_drag_event(
                pygame.event.Event(pygame.MOUSEMOTION, pos=pixel_center(pixel_x)), None
            )

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'idle[1], which the canvas no longer shows'
    )
    @pytest.mark.parametrize('moves', [0, 2], ids=['click', 'drag'])
    def test_a_stroke_whose_frame_moved_unseen_is_recorded_on_its_own_frame(self, moves):
        canvas, animated_sprite = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        canvas.active_color = RED_RGBA
        painted_frame = animated_sprite.animation_data['idle'][0]
        self._stroke(canvas, moves=moves)
        # A frame writer that does not end the stroke first: the painted frame moves to 1
        inserted_frame = SpriteFrame(pygame.Surface((CANVAS_SIZE, CANVAS_SIZE)))
        inserted_frame.set_pixel_data([BLACK_RGBA] * PIXEL_COUNT)
        animated_sprite.add_frame('idle', inserted_frame, 0)

        canvas.end_stroke()

        assert parent_scene.pixel_change_submits == 0
        assert len(parent_scene.frame_submits) == 1
        animation, frame_index, pending = parent_scene.frame_submits[0]
        assert (animation, frame_index) == ('idle', 1)
        assert sorted(pending) == [(x, 0) for x in range(1 + moves)]
        assert all(change[3] == RED_RGBA for change in pending.values())
        assert painted_frame.get_pixel_data()[: 1 + moves] == [RED_RGBA] * (1 + moves)
        assert inserted_frame.get_pixel_data()[: 1 + moves] == [BLACK_RGBA] * (1 + moves)
        # The stroke has ended: ending strokes again records nothing more
        canvas.end_stroke()
        assert len(parent_scene.frame_submits) == 1

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'left the sprite unseen; it is dropped'
    )
    @pytest.mark.parametrize('moves', [0, 2], ids=['click', 'drag'])
    def test_a_stroke_whose_frame_left_the_sprite_unseen_is_dropped(self, moves):
        canvas, animated_sprite = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        canvas.active_color = RED_RGBA
        self._stroke(canvas, moves=moves)
        remaining_frames = animated_sprite.animation_data['idle'][1:]
        remaining_pixels = [list(frame.get_pixel_data()) for frame in remaining_frames]
        # A frame writer that does not end the stroke first: the painted frame is removed
        del animated_sprite.animation_data['idle'][0]

        canvas.end_stroke()

        assert parent_scene.pixel_change_submits == 0
        assert parent_scene.frame_submits == []
        assert parent_scene.current_pixel_changes_dict == {}
        assert [frame.get_pixel_data() for frame in remaining_frames] == remaining_pixels
        # The stroke has ended: ending strokes again records nothing
        canvas.end_stroke()
        assert parent_scene.frame_submits == []

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'idle[1], which the canvas no longer shows'
    )
    def test_without_an_editor_a_moved_stroke_still_paints_only_its_own_frame(self):
        """A canvas with no editor (a test's, or one being built) records nothing, but paints."""
        canvas, animated_sprite = _make_real_canvas()
        canvas.parent_scene = None
        canvas.active_color = RED_RGBA
        painted_frame = animated_sprite.animation_data['idle'][0]
        self._stroke(canvas, moves=2)
        inserted_frame = SpriteFrame(pygame.Surface((CANVAS_SIZE, CANVAS_SIZE)))
        inserted_frame.set_pixel_data([BLACK_RGBA] * PIXEL_COUNT)
        animated_sprite.add_frame('idle', inserted_frame, 0)

        canvas.end_stroke()

        assert painted_frame.get_pixel_data()[1:3] == [RED_RGBA] * 2
        assert inserted_frame.get_pixel_data()[:3] == [BLACK_RGBA] * 3

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'left the sprite unseen; it is dropped'
    )
    def test_without_an_editor_a_stroke_whose_frame_left_is_dropped(self):
        canvas, animated_sprite = _make_real_canvas()
        canvas.parent_scene = None
        canvas.active_color = RED_RGBA
        self._stroke(canvas, moves=2)
        remaining_frames = animated_sprite.animation_data['idle'][1:]
        remaining_pixels = [list(frame.get_pixel_data()) for frame in remaining_frames]
        del animated_sprite.animation_data['idle'][0]

        canvas.end_stroke()

        assert [frame.get_pixel_data() for frame in remaining_frames] == remaining_pixels

    def test_a_frame_inserted_at_the_strokes_place_and_shown_ends_the_stroke(self, mocker):
        """The frame at the stroke's place is another frame, so showing it ends the stroke."""
        canvas, animated_sprite = _make_real_canvas()
        canvas.parent_scene = None
        self._stroke(canvas, moves=0)
        ends = mocker.patch.object(canvas, 'end_stroke')
        animated_sprite.add_frame(
            'idle', SpriteFrame(pygame.Surface((CANVAS_SIZE, CANVAS_SIZE))), 0
        )

        canvas.show_frame('idle', 0)

        ends.assert_called_once_with()

    @pytest.mark.parametrize(('animation', 'frame'), [('missing', 0), ('idle', 3), ('idle', -1)])
    def test_a_place_with_no_frame_is_not_the_strokes_frame(self, mocker, animation, frame):
        canvas, _ = _make_real_canvas()
        canvas.parent_scene = None
        self._stroke(canvas, moves=0)
        ends = mocker.patch.object(canvas, 'end_stroke')

        canvas._end_stroke_before_showing(animation=animation, frame=frame)

        ends.assert_called_once_with()


class TestDragFrameHelpers:
    """Test the drag fast-path helpers on frames with and without pixel lists."""

    def test_old_colour_comes_from_canvas_without_a_drag_frame(self):
        """With no drag frame, the old colour is the canvas pixel."""
        canvas, _ = _make_real_canvas()
        canvas._drag_frame = None
        canvas.pixels[0] = GREEN_RGBA

        assert canvas._get_old_pixel_color(0) == GREEN_RGBA

    def test_old_colour_falls_back_to_frame_pixel_data(self):
        """A frame without a pixel list supplies the old colour from its image."""
        canvas, _ = _make_real_canvas()
        canvas._drag_frame = _frame_without_a_pixel_list(width=1, color=BLUE_RGBA)

        assert canvas._get_old_pixel_color(0) == BLUE_RGBA
        assert canvas._get_old_pixel_color(5) == TRANSPARENCY_KEY_COLOR

    def test_update_falls_back_to_set_pixel_data(self):
        """A frame without a pixel list is updated through get/set_pixel_data."""
        canvas, animated_sprite = _make_real_canvas()
        drag_frame = _frame_without_a_pixel_list(width=2)
        canvas._drag_frame = drag_frame
        animated_sprite._surface_cache = {drag_frame: pygame.Surface((2, 1))}

        canvas._update_drag_frame_pixel(1, RED_RGBA)
        canvas._update_drag_frame_pixel(9, RED_RGBA)

        assert drag_frame.get_pixel_data() == [BLACK_RGBA, RED_RGBA]
        assert drag_frame not in animated_sprite._surface_cache

    def test_a_pixel_past_a_frame_without_a_pixel_list_writes_nothing(self):
        """A drag write past the end of a frame built from a surface leaves the frame alone."""
        canvas = make_real_canvas(pixels=[BLACK_RGBA] * CANVAS_SIZE * CANVAS_SIZE)
        frame = _frame_without_a_pixel_list(width=CANVAS_SIZE, height=CANVAS_SIZE)
        canvas._drag_frame = frame

        canvas._update_drag_frame_pixel(CANVAS_SIZE * CANVAS_SIZE, RED_RGBA)

        assert frame.pixels == []
        assert frame.get_pixel_data() == [BLACK_RGBA] * CANVAS_SIZE * CANVAS_SIZE

    @pytest.mark.draws_frames
    def test_a_drag_over_a_frame_without_a_pixel_list_keeps_its_art(self):
        """A stroke over a frame built from a surface keeps every pixel it did not paint.

        bugs/2026-12-07-a-drag-over-a-frame-without-a-pixel-list-erased-it.md: the drag wrote
        nothing, the editor's next update rebuilt the frame from its empty pixel list (the key
        everywhere), and the button up saved the stroke over that, so the frame's art was lost.

        The stroke starts off the canvas, as the editor allows: it sends a left drag over the
        canvas to the canvas wherever the button went down (BitmapEditorScene's
        on_left_mouse_drag_event). A press on the canvas paints through the interface first,
        which gives the frame a pixel list, so a stroke begun on the canvas never met the bug.
        The real running editor's frame runs the editor's update between the drag and the
        button up.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            frame = _frame_without_a_pixel_list(
                width=canvas.pixels_across, height=canvas.pixels_tall, color=BLUE_RGBA
            )
            canvas.animated_sprite.animation_data[editor.scene.selected_animation][0] = frame
            editor.choose_color(RED_RGBA[:3])
            press_off_the_canvas = _place_off_the_canvas(editor)
            editor.mouse_down(press_off_the_canvas)
            editor.run_frame(_held_motion(editor.canvas_point(x=1, y=0)))

            editor.mouse_up(press_off_the_canvas)

            frame_pixels = frame.get_pixel_data()
            assert frame_pixels[1] == RED_RGBA
            assert frame_pixels[0] == BLUE_RGBA
            assert frame_pixels[-1] == BLUE_RGBA

    @pytest.mark.draws_frames
    def test_a_drag_past_a_smaller_frame_without_a_pixel_list_keeps_its_art(self):
        """A stroke past the end of a smaller frame built from a surface leaves the frame whole.

        bugs/2026-12-07-a-drag-over-a-frame-without-a-pixel-list-erased-it.md, the second path:
        the write past the frame's end gave it no pixel list but marked it painted, and the
        editor's update rebuilt it from that empty list (the key everywhere).
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            # The frame shown becomes a smaller one, while the canvas keeps its size and pixels
            frame = _frame_without_a_pixel_list(width=2, height=2, color=BLUE_RGBA)
            canvas.animated_sprite.animation_data[editor.scene.selected_animation][0] = frame
            editor.choose_color(RED_RGBA[:3])
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            editor.run_frame(
                _held_motion(
                    editor.canvas_point(x=canvas.pixels_across - 1, y=canvas.pixels_tall - 1)
                )
            )

            editor.mouse_up(press)

            assert frame.get_pixel_data() == [BLUE_RGBA] * 4

    @pytest.mark.draws_frames
    def test_a_drag_paints_a_frame_without_a_pixel_list_as_it_goes(self):
        """A drag over a frame built from a surface shows in the frame before the button is up.

        The drag's write probed the frame for a pixel list, which every SpriteFrame has (empty
        for a frame built from a surface), so the get/set_pixel_data path for such a frame never
        ran and the frame showed nothing of the drag until the button went up.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            frame = _frame_without_a_pixel_list(
                width=canvas.pixels_across, height=canvas.pixels_tall
            )
            canvas.animated_sprite.animation_data[editor.scene.selected_animation][0] = frame
            editor.choose_color(RED_RGBA[:3])
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)

            editor.run_frame(_held_motion(editor.canvas_point(x=1, y=0)))

            assert frame.get_pixel_data()[1] == RED_RGBA
            assert frame.get_pixel_data()[0] == BLACK_RGBA
            editor.mouse_up(press)

    def test_update_without_a_drag_frame_does_nothing(self):
        """With no drag frame there is nothing to update."""
        canvas, _ = _make_real_canvas()
        canvas._drag_frame = None

        canvas._update_drag_frame_pixel(0, RED_RGBA)

        assert canvas._drag_frame is None

    def test_update_writes_the_pixel_list_and_the_frame_rebuild_draws_it(self):
        """A drag update writes the frame's pixel list; the once-a-frame rebuild draws it.

        A pixel past the end of the list is ignored.
        """
        canvas, animated_sprite = _make_real_canvas()
        frame = animated_sprite.animation_data['idle'][0]
        canvas._drag_frame = frame
        canvas._drag_frame_painted = True

        canvas._update_drag_frame_pixel(0, RED_RGBA)
        canvas._update_drag_frame_pixel(PIXEL_COUNT + 1, RED_RGBA)
        assert frame.pixels[0] == RED_RGBA

        canvas.rebuild_frame_painted_by_drag()

        assert tuple(frame.image.get_at((0, 0))) == RED_RGBA
        assert canvas._drag_frame_painted is False

    def test_a_drag_without_a_frame_still_tells_the_film_strips(self):
        """A drag that painted only the canvas (no frame to paint) still updates the film strips."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        canvas._drag_frame = None
        canvas._drag_frame_painted = True

        canvas.rebuild_frame_painted_by_drag()

        assert parent_scene.film_strip_coordinator.names() == ['pixel_update']
        assert canvas._drag_frame_painted is False

    def test_no_rebuild_without_a_painted_drag_frame(self, mocker):
        """With nothing painted since the last frame, the frame is not rebuilt."""
        canvas, animated_sprite = _make_real_canvas()
        frame = animated_sprite.animation_data['idle'][0]
        canvas._drag_frame = frame
        rebuilds = mocker.spy(frame, 'set_pixel_data')

        canvas.rebuild_frame_painted_by_drag()

        assert rebuilds.call_count == 0

    def test_cache_drag_frame_without_the_animation_is_none(self):
        """Caching the drag frame of a missing animation stores None."""
        canvas, _ = _make_real_canvas()
        canvas.current_animation = 'missing'

        canvas._cache_drag_frame()

        assert canvas._drag_frame is None

    def test_flush_skips_a_missing_animation(self):
        """Flushing drag pixels for a missing animation changes no frame."""
        canvas, animated_sprite = _make_real_canvas()
        canvas._drag_pixels = {(0, 0): (0, 0, BLACK_RGBA, RED_RGBA)}
        canvas.current_animation = 'missing'

        canvas._flush_batched_drag_pixels()

        assert animated_sprite.animation_data['idle'][0].get_pixel_data()[0] != RED_RGBA

    def test_flush_skips_pixels_outside_the_frame(self):
        """Drag pixels beyond the frame are not written."""
        canvas, animated_sprite = _make_real_canvas()
        canvas._drag_pixels = {(0, 9): (0, 9, BLACK_RGBA, RED_RGBA)}

        canvas._flush_batched_drag_pixels()

        assert RED_RGBA not in animated_sprite.animation_data['idle'][0].get_pixel_data()

    def test_sync_failure_is_tolerated(self):
        """A frame that cannot take its own pixels back is left as it is."""
        canvas, _ = _make_real_canvas()

        class RefusingFrame:
            """A frame whose set_pixel_data fails."""

            pixels = (RED_RGBA,)

            def set_pixel_data(self, pixels):
                """Refuse the pixels.

                Raises:
                    ValueError: Always.

                """
                raise ValueError(pixels)

        canvas._drag_frame = RefusingFrame()

        canvas._sync_drag_frame_surface()

        assert canvas._drag_frame.pixels == (RED_RGBA,)

    def test_submit_to_undo_queues_changes_for_the_scene(self, bitmap_editor):
        """Drag changes become one undo step of the editor's, which puts the old colours back."""
        canvas = bitmap_editor.canvas
        canvas._drag_pixels = {(0, 0): (0, 0, BLACK_RGBA, RED_RGBA)}

        canvas._submit_drag_pixel_changes_to_undo()
        bitmap_editor.handle_undo()

        assert bitmap_editor.current_pixel_changes_dict == {}
        assert tuple(canvas.pixels[0]) == BLACK_RGBA

    def test_submit_to_undo_keeps_the_first_old_colour_of_a_clicked_pixel(self, bitmap_editor):
        """A pixel the click already changed keeps the colour it had before the click."""
        canvas = bitmap_editor.canvas
        bitmap_editor.current_pixel_changes_dict[0, 0] = (0, 0, BLACK_RGBA, GREEN_RGBA)
        canvas._drag_pixels = {
            (0, 0): (0, 0, GREEN_RGBA, RED_RGBA),
            (1, 0): (1, 0, BLACK_RGBA, RED_RGBA),
        }

        canvas._submit_drag_pixel_changes_to_undo()
        bitmap_editor.handle_undo()

        assert [tuple(pixel) for pixel in canvas.pixels[:2]] == [BLACK_RGBA, BLACK_RGBA]

    def test_submit_to_undo_without_changes_queues_nothing(self, bitmap_editor):
        """With no drag changes nothing is queued and no undo step is made."""
        canvas = bitmap_editor.canvas
        canvas._drag_pixels = {}

        canvas._submit_drag_pixel_changes_to_undo()

        assert bitmap_editor.current_pixel_changes_dict == {}
        assert not bitmap_editor.undo_redo_manager.can_undo_frame(
            canvas.current_animation, canvas.current_frame
        )


class TestPixelUpdateAndFrameSync:
    """Test on_pixel_update_event and _update_animated_sprite_frame."""

    def test_pixel_update_writes_the_frame_and_notifies(self):
        """A pixel update paints the canvas, rebuilds the frame image and tells the strips."""
        canvas, animated_sprite = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        trigger = type('Trigger', (), {'pixel_number': 5, 'pixel_color': RED_RGBA})()

        canvas.on_pixel_update_event(None, trigger)

        assert canvas.pixels[5] == RED_RGBA
        assert tuple(animated_sprite.animation_data['idle'][0].image.get_at((1, 1))) == RED_RGBA
        assert parent_scene.film_strip_coordinator.names() == [
            'pixel_update',
            'animated_sprite_update',
        ]

    def test_frame_sync_skips_an_unknown_frame(self):
        """Syncing a frame index past the end of the animation changes nothing."""
        canvas, animated_sprite = _make_real_canvas()
        canvas.current_frame = 99
        original_image = animated_sprite.animation_data['idle'][0].image

        canvas._update_animated_sprite_frame()

        assert animated_sprite.animation_data['idle'][0].image is original_image


class TestSaving:
    """Test on_save_file_event and _save_as_static_sprite."""

    def test_single_frame_animation_is_saved_as_a_static_sprite(self, tmp_path):
        """A one-frame animation saves as a static sprite that loads back with its pixels."""
        canvas, _ = _make_real_canvas(frame_count=1)
        canvas.animated_sprite.name = 'idle'
        canvas.animated_sprite.animation_data['idle'][0].set_pixel_data([RED_RGBA] * PIXEL_COUNT)
        save_path = tmp_path / 'single.toml'

        canvas.on_save_file_event(str(save_path))

        saved_text = save_path.read_text()
        assert '[[animation]]' not in saved_text
        loaded = AnimatedSprite()
        loaded.load(str(save_path))
        first_animation = next(iter(loaded.animation_data.values()))
        assert first_animation[0].get_pixel_data()[0][:3] == RED_RGB

    def test_multi_frame_animation_is_saved_as_an_animation(self, tmp_path):
        """A multi-frame animation saves every frame."""
        canvas, _ = _make_real_canvas(frame_count=2)
        save_path = tmp_path / 'multi.toml'

        canvas.on_save_file_event(str(save_path))

        loaded = AnimatedSprite()
        loaded.load(str(save_path))
        assert len(loaded.animation_data['idle']) == 2

    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy', 'Error saving file')
    def test_save_failure_is_raised(self, tmp_path):
        """A save into a missing directory raises the OSError."""
        canvas, _ = _make_real_canvas(frame_count=2)

        with pytest.raises(OSError, match='missing'):
            canvas.on_save_file_event(str(tmp_path / 'missing' / 'sprite.toml'))

    def test_a_written_file_is_not_yet_noted_as_saved_by_the_canvas(self, tmp_path):
        """The canvas writes the file; noting the sprite as saved is the Save dialog's on_saved.

        In a browser the file still has to be handed to the player after it is written; a
        refused hand-over must leave the changes unsaved (review N-1 of
        bugs/2026-12-13-browser-failed-file-open-is-silent.md; the editor-level behavior is in
        test_bitmappy_quit_prompt.py).
        """
        canvas, _ = _make_real_canvas(frame_count=2)
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.on_save_file_event(str(tmp_path / 'multi.toml'))

        assert (tmp_path / 'multi.toml').is_file()
        assert parent_scene.contents_remembered_as_saved == 0

    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy', 'Error saving file')
    def test_a_failed_save_does_not_tell_the_editor(self, tmp_path):
        """A save that raised leaves the editor's saved sprite as it was."""
        canvas, _ = _make_real_canvas(frame_count=2)
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        with pytest.raises(OSError, match='missing'):
            canvas.on_save_file_event(str(tmp_path / 'missing' / 'sprite.toml'))

        assert parent_scene.contents_remembered_as_saved == 0


class TestSavingOneFrameInTheRunningEditor:
    """One animation of one frame, changed, saved and loaded in the real editor.

    bugs/2026-12-16-a-one-frame-sprite-lost-its-name-and-duration-on-save.md
    """

    @staticmethod
    def _save(editor: UndoingEditor, path: Path) -> tuple[bool, dict[str, list[float]]]:
        """Save the canvas and read the file back.

        Returns:
            tuple[bool, dict[str, list[float]]]: Whether the file is in the still form, and
            each loaded animation's frame durations.

        """
        editor.scene.canvas.on_save_file_event(str(path))
        loaded = AnimatedSprite(str(path))
        return '[[animation]]' not in path.read_text(encoding='utf-8'), {
            name: [frame.duration for frame in frames] for name, frames in loaded.animations.items()
        }

    @pytest.mark.draws_frames
    def test_a_renamed_animation_keeps_its_name_and_duration(self, tmp_path):
        """Renamed to idle with a 3.0 second frame, it loads as that."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'idle')
            editor.scene.canvas.animated_sprite.animations['idle'][0].duration = 3.0

            saved = self._save(editor, tmp_path / 'saved.toml')

        assert saved == (False, {'idle': [3.0]})

    @pytest.mark.draws_frames
    def test_a_new_canvas_is_a_still_picture_until_renamed_and_after_an_undo(self, tmp_path):
        """The editor's own names are nobody's choice; Ctrl+Z after a rename is still again."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            at_start = self._save(editor, tmp_path / 'start.toml')
            editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'idle')
            editor.settle()
            renamed = self._save(editor, tmp_path / 'renamed.toml')
            editor.press_with_control(pygame.K_z)
            undone = self._save(editor, tmp_path / 'undone.toml')
            editor.scene.on_new_file_event('8x8')
            editor.discard_changes_if_asked()
            new_canvas = self._save(editor, tmp_path / 'new.toml')

        assert at_start == (True, {'animated_sprite': [0.5]})
        assert renamed == (False, {'idle': [0.5]})
        assert undone == at_start
        assert new_canvas == (True, {'new_canvas': [0.5]})

    @pytest.mark.draws_frames
    def test_an_opened_still_renamed_still_does_not_loop(self, tmp_path):
        """The editor loops what it previews; the saved file says what the opened one did."""
        still_file = tmp_path / 'still.toml'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            self._save(editor, still_file)
            editor.scene.load_opened_file(still_file)
            editor.discard_changes_if_asked()
            editor.settle()
            previewed_looping = editor.scene.canvas.animated_sprite.is_looping
            editor.scene.film_strip_coordinator.on_animation_rename('animated_sprite', 'idle')
            renamed = self._save(editor, tmp_path / 'renamed.toml')
            strip = editor.scene._ai_integration._build_current_strip_sprite()

        assert AnimatedSprite(str(still_file)).is_looping is False
        assert previewed_looping is True
        assert renamed == (False, {'idle': [0.5]})
        assert AnimatedSprite(str(tmp_path / 'renamed.toml')).is_looping is False
        assert 'loop = false' in strip.to_text()

    def _open_one_frame_that_stops(
        self, editor: UndoingEditor, *, source: str, reopened: bool, path: Path
    ) -> None:
        """Open a still picture, or make a New canvas, and rename it: one frame, loop = false."""
        if source == 'file':
            self._save(editor, path)
            editor.scene.load_opened_file(path)
            editor.discard_changes_if_asked()
        else:
            editor.scene.on_new_file_event('32x32')
            editor.discard_changes_if_asked()
        editor.settle()
        (unchosen_name,) = editor.scene.canvas.animated_sprite.animations
        editor.scene.film_strip_coordinator.on_animation_rename(unchosen_name, 'idle')
        editor.settle()
        self._save(editor, path)
        assert self._looping(path) == {'idle': (1, False)}
        if reopened:
            editor.scene.load_opened_file(path)
            editor.discard_changes_if_asked()
            editor.settle()

    @staticmethod
    def _looping(path: Path) -> dict[str, tuple[int, object]]:
        """Each animation's frame count and looping, as the file loads.

        Returns:
            dict[str, tuple[int, object]]: By animation name.

        """
        loaded = AnimatedSprite(str(path))
        return {
            name: (len(frames), loaded.get_animation_metadata(name)['is_looping'])
            for name, frames in loaded.animations.items()
        }

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('added_by', ['tab', 'dropped picture'])
    @pytest.mark.parametrize('reopened', [False, True], ids=['same session', 'reopened'])
    @pytest.mark.parametrize('source', ['file', 'new canvas'])
    def test_one_frame_that_stops_loops_once_it_has_more(
        self, tmp_path, source, reopened, added_by
    ):
        """Frames added to it make an animation that plays on; undone, it stops again."""
        path = tmp_path / 'sprite.toml'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            self._open_one_frame_that_stops(editor, source=source, reopened=reopened, path=path)
            if added_by == 'tab':
                editor.click_tab(animation='idle', tab_class_name='FilmTabWidget')
            else:
                editor.drop_file_at(
                    editor.write_picture(tmp_path / 'dropped.png', color=(0, 160, 0)),
                    position=editor.strip_position_off_the_frames('idle'),
                )
            self._save(editor, path)
            grown = self._looping(path)
            editor.press_with_control(pygame.K_z)
            self._save(editor, path)
            undone = self._looping(path)

        assert grown == {'idle': (2, True)}
        assert undone == {'idle': (1, False)}

    @pytest.mark.draws_frames
    def test_several_frames_that_stop_still_stop(self, tmp_path):
        """A file of two frames that says loop = false keeps it, whatever is deleted and added."""
        path = tmp_path / 'sprite.toml'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            self._save(editor, path)
            path.write_text(
                path.read_text(encoding='utf-8').replace('loop = true', 'loop = false'),
                encoding='utf-8',
            )
            editor.scene.load_opened_file(path)
            editor.discard_changes_if_asked()
            editor.settle()
            found = []
            self._save(editor, path)
            found.append(self._looping(path))
            editor.strip_sprite('strip_1').film_strip_widget._remove_frame('strip_1', 1)
            editor.settle()
            self._save(editor, path)
            found.append(self._looping(path))
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            self._save(editor, path)
            found.append(self._looping(path))

        assert found == [{'strip_1': (count, False)} for count in (2, 1, 2)]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('renamed', 'frame_count', 'is_looping'),
        [(True, 2, True), (True, 1, False), (False, 2, False)],
        ids=['grown from one that stops', 'still one frame', 'the answer chose to stop'],
    )
    def test_an_ai_answer_to_one_frame_that_stops(self, tmp_path, renamed, frame_count, is_looping):
        """An answer repeating the loop = false it was sent loops once it has several frames.

        Sent a still picture, which says nothing of looping, the AI chose loop = false itself.
        """
        path = tmp_path / 'sprite.toml'
        answer = tmp_path / 'answer.toml'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            self._save(editor, path)
            editor.scene.load_opened_file(path)
            editor.discard_changes_if_asked()
            editor.settle()
            if renamed:
                self._open_one_frame_that_stops(editor, source='file', reopened=True, path=path)
            ai_manager = editor.scene._ai_integration
            ai_manager.pending_ai_requests['request-1'] = AIRequestState(
                original_prompt='make it blink',
                last_sprite_content=ai_manager._read_canvas_sprite_as_toml(),
            )
            frames = editor.scene.canvas.animated_sprite.animations
            (frame,) = next(iter(frames.values()))
            answered = AnimatedSprite()
            answered.name = 'blinker'
            answered.add_animation('blink', [frame] * frame_count)
            answered.set_animation_metadata('blink', {'is_looping': False})
            answered.save(str(answer))
            with editor.scene.replacing_content():
                ai_manager._load_ai_sprite('request-1', answer.read_text(encoding='utf-8'))
            editor.settle()
            self._save(editor, path)

        assert self._looping(path) == {'blink': (frame_count, is_looping)}

    @pytest.mark.draws_frames
    def test_the_strip_given_to_the_ai_has_the_form_the_file_has(self):
        """A still canvas is a still example; a renamed animation keeps its name there."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            ai_manager = editor.scene._ai_integration
            still = ai_manager._build_current_strip_sprite().to_text()
            editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'idle')
            renamed = ai_manager._build_current_strip_sprite().to_text()

        assert '[[animation]]' not in still
        assert '[[animation]]\nnamespace = "idle"' in renamed
        # The start canvas loops, and so does its example
        assert 'loop = true' in renamed


class TestContentFingerprint:
    """content_fingerprint: one digest of what Save would write, for the quit prompt."""

    def test_the_same_content_gives_the_same_fingerprint(self):
        """Two canvases over equal sprites, and one canvas asked twice, agree."""
        first_canvas, _ = _make_real_canvas(frame_count=2)
        second_canvas, _ = _make_real_canvas(frame_count=2)

        assert first_canvas.content_fingerprint() == first_canvas.content_fingerprint()
        assert first_canvas.content_fingerprint() == second_canvas.content_fingerprint()

    def test_a_pixel_changed_and_changed_back_gives_the_first_fingerprint_again(self):
        """Any pixel change shows; putting the pixel back restores the fingerprint."""
        canvas, animated_sprite = _make_real_canvas(frame_count=2)
        before = canvas.content_fingerprint()
        frame = animated_sprite._animations['idle'][1]
        original_pixels = frame.get_pixel_data()

        frame.set_pixel_data([RED_RGBA, *original_pixels[1:]])
        changed = canvas.content_fingerprint()
        frame.set_pixel_data(original_pixels)

        assert changed != before
        assert canvas.content_fingerprint() == before

    def test_a_duration_an_animation_name_or_a_frame_count_changes_it(self):
        """Every part Save writes counts: frame durations, animation names, frame counts."""
        canvas, animated_sprite = _make_real_canvas(frame_count=2)
        fingerprints = {canvas.content_fingerprint()}

        animated_sprite._animations['idle'][0].duration += 0.25
        fingerprints.add(canvas.content_fingerprint())
        renamed_canvas, _ = _make_real_canvas(frame_count=2, animation_name='walk')
        fingerprints.add(renamed_canvas.content_fingerprint())
        longer_canvas, _ = _make_real_canvas(frame_count=3)
        fingerprints.add(longer_canvas.content_fingerprint())

        assert len(fingerprints) == 4

    def test_a_hitbox_a_loop_flag_or_the_animation_order_changes_it(self):
        """What the owner reported lost: a change to only these must show as unsaved."""
        for change in (
            _set_the_sprite_hitbox,
            _set_a_frame_hitbox,
            _flip_a_loop_flag,
            _reverse_the_animation_order,
        ):
            canvas, animated_sprite = _canvas_over_a_sprite_with_every_field()
            before = canvas.content_fingerprint()

            change(animated_sprite)

            assert canvas.content_fingerprint() != before, change.__name__

    def test_every_field_a_save_writes_changes_the_fingerprint(self):
        """Conservation: walk the key paths the writer emits; each one's change shows.

        The key paths are read from the text a save writes, so a field the writer gains later
        fails here until a change for it is listed: the fingerprint cannot miss it unseen.
        """
        canvas, animated_sprite = _canvas_over_a_sprite_with_every_field()
        written_document = tomllib.loads(animated_sprite.to_text())
        # The header is the same for every save: no edit can change it
        del written_document['glitchygames']
        written_key_paths = _key_paths_of(written_document)

        assert written_key_paths == set(CHANGES_BY_WRITTEN_KEY_PATH)
        for key_path, change in CHANGES_BY_WRITTEN_KEY_PATH.items():
            canvas, animated_sprite = _canvas_over_a_sprite_with_every_field()
            before = canvas.content_fingerprint()

            change(animated_sprite)

            assert canvas.content_fingerprint() != before, key_path

    def test_asking_for_the_fingerprint_changes_nothing(self):
        """No frame's surface, pixels or sharing change: it runs at every quit request."""
        canvas, animated_sprite = _canvas_over_a_sprite_with_every_field()
        frames = [frame for frames in animated_sprite._animations.values() for frame in frames]

        def seen() -> list[tuple[object, bytes, list[tuple[int, ...]], int | None, int]]:
            return [
                (
                    frame.read_only_image,
                    pygame.image.tobytes(frame.read_only_image, 'RGBA'),
                    list(frame.read_only_pixels),
                    frame.read_only_image.get_alpha(),
                    frame.read_only_image.get_flags(),
                )
                for frame in frames
            ]

        before = seen()
        shared_before = [frame.shared_surfaces for frame in frames]

        canvas.content_fingerprint()
        canvas.content_fingerprint()

        after = seen()
        assert [entry[0] for entry in after] == [entry[0] for entry in before]
        assert [entry[1:] for entry in after] == [entry[1:] for entry in before]
        assert [frame.shared_surfaces for frame in frames] == shared_before

    def test_the_fingerprint_hashes_the_text_a_save_writes_with_or_without_the_sync(self, tmp_path):
        """The save's pixel-to-surface sync leaves the text as it was: nothing to sync here.

        A frame's pixels dragged in place are what the writer reads, so the digest taken without
        the sync is the digest of the text a save writes, and the saved file holds the same
        document.
        """
        canvas, animated_sprite = _canvas_over_a_sprite_with_every_field()
        animated_sprite._animations['jump'][0].pixels[0] = (0, 0, 255, 255)
        before_text = animated_sprite.to_text()
        fingerprint = canvas.content_fingerprint()

        saved_path = tmp_path / 'saved.toml'
        canvas.on_save_file_event(str(saved_path))

        assert animated_sprite.to_text() == before_text
        assert fingerprint == canvas.content_fingerprint()
        assert tomllib.loads(saved_path.read_text()) == tomllib.loads(before_text)

    def test_sync_tolerates_frames_that_refuse_pixels(self):
        """Frames that cannot take their pixels back are skipped during the save sync."""
        canvas, animated_sprite = _make_real_canvas(frame_count=1)

        class RefusingFrame:
            """A frame whose set_pixel_data fails."""

            pixels = (RED_RGBA,)

            def set_pixel_data(self, pixels):
                """Refuse the pixels.

                Raises:
                    TypeError: Always.

                """
                raise TypeError(pixels)

        animated_sprite.animation_data['idle'].append(RefusingFrame())

        canvas._sync_all_frames_pixel_data()

        assert animated_sprite.animation_data['idle'][1].pixels == (RED_RGBA,)

    def test_sync_tolerates_a_broken_animation_table(self):
        """An animation table that cannot be read is skipped during the save sync."""
        canvas, animated_sprite = _make_real_canvas(frame_count=1)
        animated_sprite.animation_data = {'idle': None}

        canvas._sync_all_frames_pixel_data()

        assert animated_sprite.animation_data == {'idle': None}

    @pytest.mark.parametrize(
        ('animations', 'message'),
        [({}, 'No animations found'), ({'idle': []}, 'No frames found in animation')],
    )
    def test_static_save_without_frames_is_refused(self, animations, message):
        """Saving a static sprite with no animation or no frame raises ValueError."""
        canvas, animated_sprite = _make_real_canvas(frame_count=1)
        animated_sprite.animation_data = animations

        with pytest.raises(ValueError, match=message):
            canvas._save_as_static_sprite('unused.toml', 'toml')

    def test_static_save_of_a_sprite_without_animations_is_refused(self):
        """Saving a sprite with no animations as static raises ValueError; it is not one frame."""
        canvas, _ = _make_real_canvas(frame_count=1)
        canvas.animated_sprite = AnimatedSprite()

        with pytest.raises(ValueError, match='No animations found'):
            canvas._save_as_static_sprite('unused.toml', 'toml')
        assert canvas._is_single_frame_animation() is False


class TestLoading:
    """Test on_load_file_event and its helpers."""

    def test_loading_an_animation_shows_its_first_frame_and_notifies(self, tmp_path):
        """Loading a file replaces the sprite, plays it and tells the scene."""
        canvas, _ = _make_real_canvas()
        canvas.pixels_across = 2
        canvas.pixels_tall = 2
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'blinker.toml'
        sprite_path.write_text(ANIMATED_SPRITE_TOML)

        canvas.on_load_file_event(str(sprite_path))

        assert canvas.current_animation == 'blink'
        assert canvas.animated_sprite.is_playing
        assert canvas.pixels[0][:3] == (255, 0, 0)
        assert parent_scene.film_strip_coordinator.names()[0] == 'on_file_opened'
        assert parent_scene.debug_text.text == (
            'Enter a description of the sprite you want to create:'
        )
        assert parent_scene.new_undo_histories == 1
        # The loaded sprite is what its file holds: the editor notes it as saved
        assert parent_scene.contents_remembered_as_saved == 1

    def test_loading_a_described_sprite_shows_its_description(self, tmp_path):
        """A sprite with a description puts it in the AI text box."""
        canvas, _ = _make_real_canvas()
        canvas.pixels_across = 2
        canvas.pixels_tall = 2
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'dot.toml'
        sprite_path.write_text(STATIC_SPRITE_TOML)
        load_event = type('LoadEvent', (), {'text': str(sprite_path)})()

        canvas.on_load_file_event(load_event)

        assert parent_scene.debug_text.text == 'A tiny red dot'

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'pixel rows repaired: sprite: row widths differ (1, 2); short rows',
    )
    def test_load_with_repairs_shows_the_notice(self, tmp_path):
        """A file whose pixel rows needed repair says so below the AI text box's text."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'ragged.toml'
        sprite_path.write_text(
            '[sprite]\nname = "ragged"\npixels = """\n##\n#\n\n##\n"""\n\n'
            '[colors."#"]\nred = 255\ngreen = 0\nblue = 0\n'
        )

        canvas.on_load_file_event(str(sprite_path))

        assert parent_scene.debug_text.text == (
            'Enter a description of the sprite you want to create:'
            '\nRepaired the pixel rows of 1 block(s) while loading (details in the log). '
            'Saving writes the repaired rows.'
        )

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    def test_loading_a_blank_static_sprite_does_not_crash(self, tmp_path):
        """A sprite with no pixels to draw is reported as a load error, not a crash."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'blank.toml'
        sprite_path.write_text(
            '[sprite]\nname = "blank"\npixels = """\n\n"""\n\n'
            '[colors."#"]\nred = 255\ngreen = 0\nblue = 0\n'
        )

        canvas.on_load_file_event(str(sprite_path))

        assert parent_scene.debug_text.text.startswith('Error loading sprite:')

    def test_clean_load_shows_no_notice(self, tmp_path):
        """A file that needed no repair shows only the usual text."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'blinker.toml'
        sprite_path.write_text(ANIMATED_SPRITE_TOML)

        canvas.on_load_file_event(str(sprite_path))

        assert 'Repaired' not in parent_scene.debug_text.text

    def test_loading_a_different_size_resizes_the_canvas(self, tmp_path):
        """A sprite of another size resizes the canvas to fit it."""
        # The size math depends on the 800x600 display the conftest opens
        assert required(pygame.display.get_surface(), what='the display').get_size() == (800, 600)
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'blinker.toml'
        sprite_path.write_text(ANIMATED_SPRITE_TOML)

        canvas.on_load_file_event(str(sprite_path))

        # min(496 // 2, 400 // 2, 320 // 2) = 160 screen pixels per sprite pixel
        assert (canvas.pixels_across, canvas.pixels_tall) == (2, 2)
        assert (canvas.pixel_width, canvas.pixel_height) == (160, 160)
        assert canvas.rect.size == (320, 320)
        assert parent_scene.ai_sprite_position_updates == 1

    def test_resize_changes_only_its_own_canvas(self):
        """A resize sets the canvas's own size, never class-wide state (BUGS.md #110 item 2)."""
        # The size math depends on the 800x600 display the conftest opens
        assert required(pygame.display.get_surface(), what='the display').get_size() == (800, 600)
        resized_canvas, _ = _make_real_canvas()
        other_canvas, _ = _make_real_canvas()

        resized_canvas._resize_canvas_to_sprite_size(8, 6)

        assert (resized_canvas.pixels_across, resized_canvas.pixels_tall) == (8, 6)
        assert (other_canvas.pixels_across, other_canvas.pixels_tall) == (
            CANVAS_SIZE,
            CANVAS_SIZE,
        )
        assert 'WIDTH' not in vars(AnimatedCanvasSprite)
        assert 'HEIGHT' not in vars(AnimatedCanvasSprite)

    def test_large_sprite_gets_the_minimum_pixel_size(self):
        """A 128x128 sprite is drawn with the minimum pixel size."""
        # The size math depends on the 800x600 display the conftest opens
        assert required(pygame.display.get_surface(), what='the display').get_size() == (800, 600)
        canvas, _ = _make_real_canvas()

        canvas._resize_canvas_to_sprite_size(128, 128)

        assert canvas.pixel_width == 2
        assert canvas.rect.size == (256, 256)

    def test_inside_another_game_the_canvas_fits_its_own_screen(self):
        """In an Arcade tile the canvas is sized from the tile's render target, not the window.

        The same 8x6 sprite fits the 800x600 display one way and a short 800x200 target another;
        Bitmappy once read pygame.display.get_surface() here, the host's window inside a tile.
        """
        on_the_display, _ = _make_real_canvas()
        on_the_display._resize_canvas_to_sprite_size(8, 6)
        in_a_tile, _ = _make_real_canvas()

        inner = EngineContext(name='tile')
        with inner.active():
            set_render_target(surface=pygame.Surface((800, 200)))
            in_a_tile._resize_canvas_to_sprite_size(8, 6)

        assert in_a_tile.pixel_height < on_the_display.pixel_height

    def test_resizing_with_no_screen_says_so(self, mocker):
        """No display and no render target: an error naming it, not an assert stripped by -O."""
        canvas, _ = _make_real_canvas()
        mocker.patch('bitmappy.animated_canvas.display_surface', return_value=None)

        with pytest.raises(RuntimeError, match='Bitmappy has no screen'):
            canvas._resize_canvas_to_sprite_size(8, 6)

    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy', 'File not found')
    def test_missing_file_is_reported_without_raising(self, tmp_path):
        """A missing file is reported in the editor's debug text, where a load reports too."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene

        canvas.on_load_file_event(str(tmp_path / 'missing.toml'))

        assert parent_scene.debug_text.text.startswith('Error: File not found')

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    def test_unreadable_file_is_reported_without_raising(self, tmp_path):
        """A malformed file is reported in the editor's debug text instead of raising."""
        canvas, _ = _make_real_canvas()
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        sprite_path = tmp_path / 'broken.toml'
        sprite_path.write_text('[sprite\nname = = "broken"\n')

        canvas.on_load_file_event(str(sprite_path))

        assert parent_scene.debug_text.text.startswith('Error loading sprite')

    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy', 'File not found')
    def test_load_error_without_an_editor_is_only_logged(self, tmp_path):
        """With no editor to show it in, a load error is logged and nothing raises."""
        canvas, _ = _make_real_canvas()
        canvas.parent_scene = None

        canvas.on_load_file_event(str(tmp_path / 'missing.toml'))

        assert canvas.parent_scene is None

    def test_png_that_cannot_convert_is_refused(self, bitmap_editor, mocker):
        """A PNG that does not convert (injected) raises ValueError from the loader."""
        mocker.patch.object(bitmap_editor._file_io, 'convert_png_to_bitmappy', return_value=None)

        with pytest.raises(ValueError, match='Failed to convert PNG'):
            bitmap_editor.canvas._load_sprite_from_file('picture.png')

    def test_png_without_an_editor_is_refused(self):
        """A canvas with no editor has no file I/O to convert a PNG with: ValueError."""
        canvas, _ = _make_real_canvas()
        canvas.parent_scene = None

        with pytest.raises(ValueError, match='no editor'):
            canvas._load_sprite_from_file('picture.png')

    def test_png_is_converted_before_loading(self, bitmap_editor, mocker):
        """A PNG is loaded from the sprite text the editor's file I/O converted it to."""
        convert = mocker.patch.object(
            bitmap_editor._file_io, 'convert_png_to_bitmappy', return_value=ANIMATED_SPRITE_TOML
        )

        loaded_sprite = bitmap_editor.canvas._load_sprite_from_file('picture.png')

        assert list(loaded_sprite.animation_data) == ['blink']
        assert convert.call_args.args == ('picture.png',)

    def test_png_loads_through_the_load_dialog(self, bitmap_editor, tmp_path):
        """A real PNG loaded through on_load_file_event ends on the canvas (BUGS.md #89)."""
        canvas = bitmap_editor.canvas
        image = pygame.Surface((canvas.pixels_across, canvas.pixels_tall))
        image.fill(RED_RGB)
        image_path = tmp_path / 'red.png'
        pygame.image.save(image, str(image_path))

        load_sprite_into_open_canvas(canvas, str(image_path))

        assert not bitmap_editor.debug_text.text.startswith('Error')
        assert canvas.pixels[0][:3] == RED_RGB
        # The editor rebuilt its film strips for the loaded sprite
        assert list(bitmap_editor.film_strips) == list(canvas.animated_sprite.animations)

    def test_sprite_load_callback_is_used_without_a_parent_scene(self):
        """Without a parent scene, the canvas's own on_sprite_loaded callback is called."""
        canvas, animated_sprite = _make_real_canvas()
        loaded_sprites = []
        canvas.on_sprite_loaded = loaded_sprites.append

        canvas._update_ui_components(animated_sprite)

        assert loaded_sprites == [animated_sprite]

    def test_sprite_without_frames_for_its_animation_keeps_the_canvas_size(self):
        """A loaded sprite with no frames to size the canvas by leaves the canvas as it is.

        An AnimatedSprite has no size of its own (only its frames do), so the old probe for one
        never found it.
        """
        canvas, _ = _make_real_canvas()

        canvas._check_and_resize_canvas(AnimatedSprite())

        assert (canvas.pixels_across, canvas.pixels_tall) == (CANVAS_SIZE, CANVAS_SIZE)

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        'No editor to show the description in - description not updated',
    )
    def test_finalize_without_a_parent_scene_keeps_going(self):
        """Finalizing a load with no parent scene still copies the frame to the canvas."""
        canvas, animated_sprite = _make_real_canvas()
        canvas.pixels = [GREEN_RGBA] * PIXEL_COUNT
        canvas.parent_scene = None

        canvas._finalize_sprite_loading(animated_sprite, 'sprite.toml')

        assert canvas.pixels == animated_sprite.animation_data['idle'][0].get_pixel_data()


class TestReadingAFileBeforeLoadingIt:
    """The editor reads a file before it asks about unsaved changes, then loads what it read."""

    def test_a_file_read_ahead_is_taken_without_reading_it_again(self, tmp_path, mocker):
        """``read_file_for_loading`` reads once; the load given its result takes it."""
        canvas, _ = _make_real_canvas()
        canvas.pixels_across = 2
        canvas.pixels_tall = 2
        canvas.parent_scene = ParentSceneStandIn()
        sprite_path = tmp_path / 'dot.toml'
        sprite_path.write_text(STATIC_SPRITE_TOML)
        read_file = mocker.spy(canvas, '_load_sprite_from_file')

        read_sprite = canvas.read_file_for_loading(str(sprite_path))
        assert read_sprite is not None
        assert canvas.on_load_file_event(str(sprite_path), read_sprite=read_sprite) is True

        assert read_file.call_count == 1
        assert canvas.animated_sprite is read_sprite


class TestCurrentFramePixels:
    """Test _get_current_frame_pixels fallbacks."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', "Animation 'idle' or frame 0 not found"
    )
    def test_sprite_without_animations_supplies_the_canvas_pixels(self):
        """A sprite with no animations has no pixels of its own: the canvas's are kept.

        An AnimatedSprite has neither get_pixel_data nor a pixel list (its frames do), so the
        old probes for them never found either.
        """
        canvas, _ = _make_real_canvas()
        canvas.pixels = [RED_RGB] * PIXEL_COUNT
        canvas.animated_sprite = AnimatedSprite()

        assert canvas._get_current_frame_pixels() == [RED_RGBA] * PIXEL_COUNT

    def test_a_frame_of_rgb_pixels_supplies_them_as_rgba(self):
        """The shown frame supplies the pixels, an RGB pixel made opaque RGBA."""
        canvas, animated_sprite = _make_real_canvas()
        animated_sprite.animation_data['idle'][0].set_pixel_data([RED_RGB] * PIXEL_COUNT)

        assert canvas._get_current_frame_pixels() == [RED_RGBA] * PIXEL_COUNT

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'No current frame pixels to copy to canvas'
    )
    def test_copy_without_frame_pixels_keeps_the_canvas(self, mocker):
        """When there are no frame pixels, the canvas keeps what it has."""
        canvas, _ = _make_real_canvas()
        mocker.patch.object(canvas, '_get_current_frame_pixels', return_value=[])
        canvas.pixels = [GREEN_RGBA] * PIXEL_COUNT

        canvas._copy_sprite_to_canvas()

        assert canvas.pixels == [GREEN_RGBA] * PIXEL_COUNT


class TestNavigationEdges:
    """Test frame and animation navigation where there is nothing to move to."""

    def test_frame_steps_on_an_unknown_animation_change_nothing(self):
        """next_frame and previous_frame keep the frame for an animation not in the sprite."""
        canvas, _ = _make_real_canvas()
        canvas.current_animation = 'missing'
        canvas.current_frame = 1

        canvas.next_frame()
        canvas.previous_frame()

        assert (canvas.current_animation, canvas.current_frame) == ('missing', 1)

    def test_animation_steps_without_animations_change_nothing(self):
        """next_animation and previous_animation do nothing when the sprite has no animations."""
        canvas, animated_sprite = _make_real_canvas()
        animated_sprite.animation_data = {}
        canvas.current_frame = 1

        canvas.next_animation()
        canvas.previous_animation()

        assert (canvas.current_animation, canvas.current_frame) == ('idle', 1)

    def test_animation_steps_with_only_empty_others_change_nothing(self):
        """When every other animation has no frames, stepping changes neither canvas nor strip."""
        canvas, animated_sprite = _make_real_canvas()
        animated_sprite.animation_data = {'empty': [], **animated_sprite.animation_data}
        parent_scene = ParentSceneStandIn()
        canvas.parent_scene = parent_scene
        canvas.current_frame = 2

        canvas.previous_animation()
        canvas.next_animation()

        assert (canvas.current_animation, canvas.current_frame) == ('idle', 2)
        assert not [
            name
            for name, _ in parent_scene.film_strip_coordinator.notifications
            if name == 'switch_to_film_strip'
        ]

    def test_set_frame_out_of_range_changes_nothing(self):
        """A frame index past the end of the animation is ignored."""
        canvas, animated_sprite = _make_real_canvas()
        canvas.current_frame = 1

        canvas.set_frame(7)

        assert canvas.current_frame == 1
        assert animated_sprite.current_frame == 0


class TestDragEdges:
    """Test drag handling with no drag frame, no scene or extra pixels."""

    def test_rebuild_ignores_pixels_past_the_image(self):
        """Pixels beyond width x height are not drawn into the frame image."""
        canvas, animated_sprite = _make_real_canvas()
        frame = animated_sprite.animation_data['idle'][0]
        frame.pixels = [RED_RGBA] * PIXEL_COUNT + [GREEN_RGBA] * 3

        canvas._rebuild_frame_image_from_pixels(frame)

        image = frame.image
        assert all(
            tuple(image.get_at((pixel_x, pixel_y))) == RED_RGBA
            for pixel_y in range(CANVAS_SIZE)
            for pixel_x in range(CANVAS_SIZE)
        )

    @pytest.mark.draws_frames
    def test_drag_on_an_unknown_animation_without_a_scene_still_paints_the_canvas(self, mocker):
        """A drag with no frame to cache and no scene paints the canvas and redraws.

        In the running editor the frame's own drawing clears the dirty mark, so the repaint it
        leads to (``force_redraw``) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.choose_color(RED_RGBA[:3])
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            animation = canvas.current_animation
            canvas.current_animation = 'missing'
            canvas.parent_scene = None
            repainted = mocker.spy(canvas, 'force_redraw')

            for pixel_x in range(3):
                editor.run_frame(_held_motion(editor.canvas_point(x=pixel_x, y=0)))

            assert canvas._drag_frame is None
            assert canvas.pixels[:3] == [RED_RGBA] * 3
            assert repainted.call_count >= 1
            canvas.current_animation = animation
            canvas.parent_scene = editor.scene
            editor.mouse_up(press)

    def test_sync_of_a_frame_without_pixels_changes_nothing(self):
        """A drag frame with an empty pixel list is not synced."""
        canvas, _ = _make_real_canvas()
        synced = []
        canvas._drag_frame = type(
            'EmptyFrame',
            (),
            {'pixels': [], 'set_pixel_data': lambda self, pixels: synced.append(pixels)},
        )()

        canvas._sync_drag_frame_surface()

        assert synced == []

    def test_cleanup_with_no_drag_frame_forgets_it(self):
        """Cleaning up after a drag with no frame drops the drag frame reference."""
        canvas, _ = _make_real_canvas()
        canvas._drag_active = True
        canvas._drag_frame = None

        canvas._cleanup_drag_state()

        assert canvas._drag_active is False
        assert canvas._drag_frame is None

    def test_cleanup_forgets_the_drag_frame_and_its_pending_rebuild(self):
        """Ending a drag forgets its frame and leaves no rebuild pending."""
        canvas, animated_sprite = _make_real_canvas()
        canvas._drag_frame = animated_sprite.animation_data['idle'][0]
        canvas._drag_frame_painted = True

        canvas._cleanup_drag_state()

        assert canvas._drag_frame is None
        assert canvas._drag_frame_painted is False

    @pytest.mark.draws_frames
    def test_mouse_up_without_drag_pixels_or_scene_syncs_the_frame(self):
        """Releasing a drag with no batched pixels and no scene still updates the frame image.

        The press is off the canvas, so the release reaches it by the editor's route (BUGS.md #120).
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            press = _place_off_the_canvas(editor)
            editor.mouse_down(press)
            frame = canvas.animated_sprite.animation_data[editor.scene.selected_animation][0]
            canvas.parent_scene = None
            canvas._drag_active = True
            canvas._drag_pixels = {}
            canvas._drag_frame = frame
            canvas.pixels[0] = GREEN_RGBA
            frame.pixels[0] = GREEN_RGBA

            editor.mouse_up(press)

            assert tuple(frame.image.get_at((0, 0))) == GREEN_RGBA
            assert canvas._drag_active is False
            canvas.parent_scene = editor.scene


class TestHoverEdges:
    """Test mouse motion that changes no hover state."""

    @pytest.mark.draws_frames
    def test_moving_over_the_border_without_a_hovered_pixel_keeps_it_clear(self, mocker):
        """Over the canvas but off the pixel grid, with no hovered pixel, nothing is redrawn.

        In the running editor the frame's own drawing clears the dirty mark, so the repaint it
        leads to (``force_redraw``) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            canvas.rect.width += canvas.pixel_width
            editor.move_mouse((canvas.rect.right - 1, canvas.rect.y + 2))
            editor.settle()
            assert canvas.is_hovered
            assert canvas.hovered_pixel is None
            repainted = mocker.spy(canvas, 'force_redraw')

            editor.move_mouse((canvas.rect.right - 1, canvas.rect.y + 1))

            assert canvas.hovered_pixel is None
            assert repainted.call_count == 0
            canvas.rect.width -= canvas.pixel_width

    @pytest.mark.draws_frames
    def test_motion_within_the_hovered_pixel_does_not_redraw(self, mocker):
        """Moving inside the pixel already outlined changes nothing, so nothing is redrawn.

        In the running editor the frame's own drawing clears the dirty mark, so the repaint it
        leads to (``force_redraw``) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.move_mouse(_inside_pixel(canvas, pixel_x=1, pixel_y=2, offset=1))
            editor.settle()
            repainted = mocker.spy(canvas, 'force_redraw')

            editor.move_mouse(_inside_pixel(canvas, pixel_x=1, pixel_y=2, offset=5))
            editor.move_mouse(_inside_pixel(canvas, pixel_x=1, pixel_y=2, offset=9))

            assert canvas.hovered_pixel == (1, 2)
            assert repainted.call_count == 0

    @pytest.mark.draws_frames
    def test_moving_to_a_new_pixel_redraws(self, mocker):
        """Moving onto another pixel outlines it, and the canvas redraws once.

        In the running editor the frame's own drawing clears the dirty mark, so the repaint it
        leads to (``force_redraw``) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.move_mouse(_inside_pixel(canvas, pixel_x=1, pixel_y=2, offset=1))
            editor.settle()
            repainted = mocker.spy(canvas, 'force_redraw')

            editor.move_mouse(_inside_pixel(canvas, pixel_x=2, pixel_y=2, offset=1))

            assert canvas.hovered_pixel == (2, 2)
            assert repainted.call_count == 1

    @pytest.mark.draws_frames
    def test_leaving_the_canvas_clears_the_outline(self, mocker):
        """Leaving the canvas clears the hovered pixel and redraws without the outline.

        In the running editor the frame's own drawing clears the dirty mark, so the repaint it
        leads to (``force_redraw``) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            editor.move_mouse(_inside_pixel(canvas, pixel_x=1, pixel_y=2, offset=1))
            editor.settle()
            repainted = mocker.spy(canvas, 'force_redraw')

            editor.move_mouse(_place_off_the_canvas(editor))

            assert canvas.hovered_pixel is None
            assert canvas.is_hovered is False
            assert repainted.call_count == 1

    @pytest.mark.draws_frames
    def test_moving_elsewhere_while_not_hovering_changes_nothing(self, mocker):
        """Outside the canvas, with no hover state to clear, nothing is redrawn.

        In the running editor the frame's own drawing clears the dirty mark, so the repaint it
        leads to (``force_redraw``) is watched instead.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            repainted = mocker.spy(canvas, 'force_redraw')
            # A cursor hidden by something else stays hidden: the canvas does not show it
            pygame.mouse.set_visible(False)
            try:
                editor.move_mouse(_place_off_the_canvas(editor))

                assert canvas.is_hovered is False
                assert repainted.call_count == 0
                assert pygame.mouse.get_visible() is False
            finally:
                # The test's own hidden cursor is the test's to show again
                pygame.mouse.set_visible(True)


class TestCanvasSurfacesWithShortPixels:
    """Test the canvas surfaces when the pixel list is shorter than the grid."""

    def test_build_surface_leaves_missing_pixels_transparent(self):
        """Grid cells with no pixel stay fully transparent in the built surface."""
        canvas, _ = _make_real_canvas()
        canvas.pixels = [RED_RGBA] * 2

        surface = canvas._build_surface_from_canvas_pixels()

        assert tuple(surface.get_at((1, 0))) == RED_RGBA
        assert tuple(surface.get_at((2, 0)))[3] == 0

    def test_canvas_surface_leaves_missing_pixels_transparent(self):
        """Grid cells with no pixel stay fully transparent in the film strip surface."""
        canvas, _ = _make_real_canvas()
        canvas.pixels = [BLUE_RGBA] * 2

        surface = canvas.get_canvas_surface()

        assert tuple(surface.get_at((1, 0))) == BLUE_RGBA
        assert tuple(surface.get_at((3, 3)))[3] == 0


class TestSpriteStateEdges:
    """Test loading and saving helpers on sprites with little data."""

    def test_sprite_without_animations_is_not_single_frame(self):
        """A sprite with no animations is not a single-frame animation."""
        canvas, animated_sprite = _make_real_canvas()
        animated_sprite.animation_data = {}

        assert canvas._is_single_frame_animation() is False

    def test_frames_without_pixel_lists_are_left_alone_by_the_save_sync(self):
        """A frame with no pixel list keeps its image when frames are synced before saving."""
        canvas, animated_sprite = _make_real_canvas()
        frame = animated_sprite.animation_data['idle'][0]
        frame.pixels = []
        frame.image.fill(GREEN_RGBA)

        canvas._sync_all_frames_pixel_data()

        assert frame.pixels == []
        assert tuple(frame.image.get_at((0, 0))) == GREEN_RGBA

    def test_loaded_sprite_without_animations_or_size_keeps_the_canvas_size(self, mocker):
        """A loaded sprite with no animations and no get_size does not resize the canvas."""
        canvas, _ = _make_real_canvas()
        resize = mocker.patch.object(canvas, '_resize_canvas_to_sprite_size')

        canvas._check_and_resize_canvas(AnimatedSprite())

        resize.assert_not_called()

    def test_static_sprite_of_the_canvas_size_is_not_resized(self, mocker):
        """A static sprite already the canvas size leaves the canvas as it is."""
        canvas, _ = _make_real_canvas()
        resize = mocker.patch.object(canvas, '_resize_canvas_to_sprite_size')
        static_sprite = type(
            'StaticSprite',
            (),
            {'animation_data': {}, 'get_size': lambda self: (CANVAS_SIZE, CANVAS_SIZE)},
        )()

        canvas._check_and_resize_canvas(static_sprite)

        resize.assert_not_called()

    def test_sprite_without_a_current_animation_is_not_started(self):
        """A loaded sprite with no current animation is not played."""
        canvas, _ = _make_real_canvas()
        loaded_sprite = AnimatedSprite()

        canvas._setup_animation_state(loaded_sprite)

        assert not canvas.current_animation
        assert loaded_sprite.is_playing is False


# A drag in the running editor, frame by frame (the engine's frame harness: real events, update,
# draw and present): the new canvas is 64x64 and transparent, and the drag paints along one row
EDITOR_CANVAS_SIZE = '64x64'
DRAG_ROW = 20
DRAG_PIXELS = 12
DRAG_PAINT = (200, 10, 10, 255)
RGBA_LENGTH = 4


class _RunningEditor(RunningEditor):
    """The editor running in the frame harness, with helpers to drag on its canvas."""

    def __init__(self, manager) -> None:
        super().__init__(manager)
        self.scene.on_new_file_event(EDITOR_CANVAS_SIZE)
        self.canvas = self.scene.canvas
        self.canvas.active_color = DRAG_PAINT
        self.manager.run_frame()

    @property
    def frame(self) -> SpriteFrame:
        canvas = self.canvas
        return canvas.animated_sprite.frames[canvas.current_animation][canvas.current_frame]

    def cell_center(self, x: int, y: int = DRAG_ROW) -> tuple[int, int]:
        canvas = self.canvas
        return (
            int(canvas.rect.x + x * canvas.pixel_width + canvas.pixel_width // 2),
            int(canvas.rect.y + y * canvas.pixel_height + canvas.pixel_height // 2),
        )

    def press(self, x: int) -> None:
        self.run_frame(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=self.cell_center(x), button=1)
        )

    def release(self, x: int) -> None:
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=self.cell_center(x), button=1))

    def drag_motion(self, x: int) -> pygame.event.Event:
        position = self.cell_center(x)
        previous = self.cell_center(x - 1)
        return pygame.event.Event(
            pygame.MOUSEMOTION,
            pos=position,
            rel=(position[0] - previous[0], position[1] - previous[1]),
            buttons=(1, 0, 0),
        )


@pytest.fixture
def running_editor():
    """The real editor in the engine's frame harness, a new 64x64 canvas open.

    Yields:
        The running editor.

    """
    with running_editor_manager() as manager:
        yield _RunningEditor(manager)


def _visible_bounds_of(pixels, width: int) -> pygame.Rect:
    """Return the bounds of the pixels that are not alpha 0 (what a default hitbox fits)."""
    visible = [
        (index % width, index // width)
        for index, pixel in enumerate(pixels)
        if len(pixel) < RGBA_LENGTH or pixel[3] != 0
    ]
    xs = [x for x, _ in visible]
    ys = [y for _, y in visible]
    return pygame.Rect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


@pytest.mark.draws_frames
class TestDragKeepsTheFrameCurrent:
    """A drag never leaves the frame's picture behind its pixels at the end of a frame."""

    def test_after_every_drag_frame_the_frame_draws_its_pixels(self, running_editor):
        """Each drag frame ends with the frame's image and visible bounds showing its pixels."""
        editor = running_editor
        editor.press(0)

        for x in range(1, DRAG_PIXELS + 1):
            editor.run_frame(editor.drag_motion(x))

            frame = editor.frame
            assert tuple(frame.read_only_image.get_at((x, DRAG_ROW))) == DRAG_PAINT, x
            assert frame.opaque_bounds() == _visible_bounds_of(
                frame.read_only_pixels, frame.read_only_image.get_width()
            ), x

        editor.release(DRAG_PIXELS)

    def test_the_film_strip_shows_the_new_pixels_in_the_same_frame(self, running_editor, mocker):
        """Each drag frame redraws the film strip from a frame image holding the painted pixel."""
        from bitmappy.film_strip_animation import FilmStripAnimation

        editor = running_editor
        editor.press(0)
        frame_images = mocker.spy(FilmStripAnimation, 'get_frame_image')

        for x in range(1, DRAG_PIXELS + 1):
            calls_before = frame_images.call_count
            editor.run_frame(editor.drag_motion(x))

            drawn = [
                image
                for call, image in zip(
                    frame_images.call_args_list[calls_before:],
                    frame_images.spy_return_list[calls_before:],
                    strict=True,
                )
                if call.args[0] is editor.frame and image is not None
            ]
            assert drawn, x
            assert all(tuple(image.get_at((x, DRAG_ROW))) == DRAG_PAINT for image in drawn), x

        editor.release(DRAG_PIXELS)

    def test_many_drag_events_in_one_frame_rebuild_the_frame_once(self, running_editor, mocker):
        """A fast mouse (four drag events a frame) rebuilds the frame's picture once a frame."""
        editor = running_editor
        editor.press(0)
        rebuilds = mocker.spy(editor.frame, 'set_pixel_data')

        for first in range(1, DRAG_PIXELS + 1, 4):
            rebuilds.reset_mock()
            editor.run_frame(*(editor.drag_motion(x) for x in range(first, first + 4)))

            assert rebuilds.call_count == 1, first

        editor.release(DRAG_PIXELS)

    def test_hovering_within_one_pixel_redraws_the_canvas_once(self, running_editor, mocker):
        """Mouse motion over the canvas redraws it only when the hovered pixel changes."""
        editor = running_editor
        redraws = mocker.spy(editor.canvas.canvas_renderer, 'force_redraw')
        cell_x, cell_y = editor.cell_center(5)
        for offset in (-2, -1, 0, 1, 2):
            position = (cell_x + offset, cell_y)
            editor.run_frame(
                pygame.event.Event(pygame.MOUSEMOTION, pos=position, rel=(1, 0), buttons=(0, 0, 0))
            )

        assert redraws.call_count == 1
        assert editor.canvas.hovered_pixel == (5, DRAG_ROW)

    def test_undo_and_redo_take_back_and_put_back_the_whole_drag(self, running_editor):
        """The press and the drag are one stroke: one undo clears it, one redo paints it again."""
        editor = running_editor
        transparent_row = [editor.frame.read_only_pixels[DRAG_ROW * 64 + x] for x in range(13)]
        editor.press(0)
        for x in range(1, DRAG_PIXELS + 1):
            editor.run_frame(editor.drag_motion(x))
        editor.release(DRAG_PIXELS)

        editor.scene.handle_undo()
        editor.manager.run_frame()
        frame = editor.frame
        assert [frame.read_only_pixels[DRAG_ROW * 64 + x] for x in range(13)] == transparent_row
        assert [tuple(frame.read_only_image.get_at((x, DRAG_ROW)))[3] for x in range(13)] == (
            [0] * 13
        )

        editor.scene.handle_redo()
        editor.manager.run_frame()
        frame = editor.frame
        assert [frame.read_only_pixels[DRAG_ROW * 64 + x] for x in range(13)] == [DRAG_PAINT] * 13
        assert [tuple(frame.read_only_image.get_at((x, DRAG_ROW))) for x in range(13)] == (
            [DRAG_PAINT] * 13
        )
