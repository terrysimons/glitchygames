#!/usr/bin/env python3
"""Test film strip PNG drop functionality with real image files and a real film strip."""

import pygame
import pytest
from src.apps.bitmappy.tests.film_strip_support import FRAME_SIZE, make_real_animated_sprite
from src.apps.bitmappy.tests.real_editor_support import (
    animations_shown_in_slots,
    strip_slot_points,
    write_sprite_of_colored_animations,
)
from src.apps.bitmappy.tests.running_editor_support import RunningEditor, running_editor_manager

from bitmappy.film_strip import FilmStripWidget
from bitmappy.film_strip_sprite import FilmStripSprite
from glitchygames import events
from glitchygames.input.state import InputSnapshot, set_current_input

# The colour of the dropped image: far from magenta and from the strip's own frame colours
DROPPED_IMAGE_COLOR = (12, 200, 34)
OPAQUE_ALPHA = 255
# Where the film strip sprite sits on the screen
STRIP_X = 0
STRIP_Y = 0


def install_mouse_position(position: tuple[int, int]) -> None:
    """Make the frame's polled mouse position ``position`` (drop events carry none).

    The autouse ``reset_engine_sources`` fixture (tests/harness.py) resets it after the test.
    """
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=position,
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        ),
    )


def drop_file_event(path) -> events.DropFileEvent:
    """Build a real DROPFILE event for a file.

    Returns:
        The event.

    """
    return events.DropFileEvent(pygame.DROPFILE, file=str(path))


def frame_rgba_pixels(frame) -> set[tuple[int, int, int, int]]:
    """Read every distinct RGBA colour of a frame's image, in bulk.

    Returns:
        The set of colours.

    """
    image = frame.image
    color_planes = pygame.surfarray.array3d(image).reshape(-1, 3)
    alpha_plane = pygame.surfarray.array_alpha(image).reshape(-1)
    return {
        (int(red), int(green), int(blue), int(alpha))
        for (red, green, blue), alpha in zip(color_planes, alpha_plane, strict=True)
    }


class TestFilmStripDropPNG:
    """Test film strip PNG drop functionality."""

    @pytest.fixture(autouse=True)
    def setup_film_strip(self, tmp_path):
        """Build a real film strip over a two-frame animation, and a real PNG to drop."""
        self.animated_sprite = make_real_animated_sprite(frame_counts={'test_animation': 2})
        self.film_strip_widget = FilmStripWidget(STRIP_X, STRIP_Y, 400, 100)
        self.film_strip_widget.set_animated_sprite(self.animated_sprite)
        self.film_strip_sprite = FilmStripSprite(
            self.film_strip_widget,
            x=STRIP_X,
            y=STRIP_Y,
            width=400,
            height=100,
        )

        # A smaller image than the canvas, so the drop also scales it to the canvas size
        dropped_image = pygame.Surface((FRAME_SIZE // 2, FRAME_SIZE // 2), flags=0, depth=32)
        dropped_image.fill(DROPPED_IMAGE_COLOR)
        self.png_path = tmp_path / 'dropped.png'
        pygame.image.save(dropped_image, str(self.png_path))

    def screen_position_of_frame(self, frame_index: int) -> tuple[int, int]:
        """Return the screen position of the centre of a frame's thumbnail.

        Returns:
            The screen position.

        """
        frame_rect = self.film_strip_widget.frame_layouts['test_animation', frame_index]
        return (STRIP_X + frame_rect.centerx, STRIP_Y + frame_rect.centery)

    def screen_position_off_the_frames(self) -> tuple[int, int]:
        """Return a screen position inside the film strip that is on no frame.

        Returns:
            The screen position (the centre of the animation label).

        """
        film_position = self.film_strip_widget.animation_layouts['test_animation'].center
        assert self.film_strip_widget.get_frame_at_position(film_position) is None
        return (STRIP_X + film_position[0], STRIP_Y + film_position[1])

    @pytest.mark.draws_frames
    def test_drop_png_on_existing_frame(self):
        """A PNG dropped on a frame's thumbnail, in the editor, replaces that frame's pixels."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            strip = editor.strip_sprite('strip_1')
            frames = editor.scene.canvas.animated_sprite.animations['strip_1']
            blank_frame = editor.scene.film_strip_coordinator.create_blank_frame(
                editor.scene.canvas.pixels_across, editor.scene.canvas.pixels_tall, duration=0.5
            )
            strip.film_strip_widget.event_handler.insert_frame_as_one_undo_step(blank_frame, 1)
            editor.settle()
            untouched_pixels = frames[1].get_pixel_data()
            install_mouse_position(editor.frame_position(animation='strip_1', frame=0))

            result = strip.on_drop_file_event(drop_file_event(self.png_path))

            assert result is True
            frames = editor.scene.canvas.animated_sprite.animations['strip_1']
            size = (editor.scene.canvas.pixels_across, editor.scene.canvas.pixels_tall)
            assert len(frames) == 2
            assert frames[0].get_size() == size
            assert frame_rgba_pixels(frames[0]) == {(*DROPPED_IMAGE_COLOR, OPAQUE_ALPHA)}
            assert frames[0].pixels == [(*DROPPED_IMAGE_COLOR, OPAQUE_ALPHA)] * (size[0] * size[1])
            assert frames[1].get_pixel_data() == untouched_pixels

    @pytest.mark.draws_frames
    def test_a_png_dropped_on_a_slot_goes_to_the_strip_shown_there(self, tmp_path):
        """Scrolled down one, a PNG dropped on the top slot replaces the frame shown there.

        A hidden strip keeps its last rect, the top slot's: the drop went to it (the first strip
        whose rect held the point), not to the strip shown in the slot.
        """
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.scene.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path, animation_names=['first', 'second', 'third']
                )
            )
            editor.settle()
            slot_points = strip_slot_points(editor.scene)
            editor.scene.film_strip_scroll_offset = 1
            editor.scene.update_film_strip_visibility()
            editor.settle()
            assert animations_shown_in_slots(editor.scene, slot_points=slot_points) == [
                'second',
                'third',
            ]
            animations = editor.scene.canvas.animated_sprite.animations
            first_pixels = animations['first'][0].get_pixel_data()
            picture = editor.write_picture(tmp_path / 'dropped.png', color=DROPPED_IMAGE_COLOR)

            editor.drop_file_at(picture, position=slot_points[0])

            animations = editor.scene.canvas.animated_sprite.animations
            assert frame_rgba_pixels(animations['second'][0]) == {
                (*DROPPED_IMAGE_COLOR, OPAQUE_ALPHA)
            }
            assert animations['first'][0].get_pixel_data() == first_pixels
            screen = pygame.display.get_surface()
            assert screen is not None
            assert tuple(screen.get_at(slot_points[0]))[:3] == DROPPED_IMAGE_COLOR

    @pytest.mark.draws_frames
    def test_drop_png_on_strip_area(self):
        """A PNG dropped on the strip, off its frames, in the editor, is appended and selected."""
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
            editor.settle()
            strip = editor.strip_sprite('strip_1')
            install_mouse_position(editor.strip_position_off_the_frames('strip_1'))

            result = strip.on_drop_file_event(drop_file_event(self.png_path))

            assert result is True
            frames = editor.scene.canvas.animated_sprite.animations['strip_1']
            assert len(frames) == 2
            assert frame_rgba_pixels(frames[-1]) == {(*DROPPED_IMAGE_COLOR, OPAQUE_ALPHA)}
            assert strip.film_strip_widget.selected_frame == len(frames) - 1
            assert editor.scene.selected_frame == len(frames) - 1

    def test_drop_unsupported_file_type(self, tmp_path):
        """Test dropping an unsupported file type returns False and changes nothing."""
        text_path = tmp_path / 'notes.txt'
        text_path.write_text('not an image')
        install_mouse_position(self.screen_position_of_frame(0))

        result = self.film_strip_sprite.on_drop_file_event(drop_file_event(text_path))

        assert result is False
        assert len(self.animated_sprite.animations['test_animation']) == 2

    def test_drop_outside_film_strip_bounds(self):
        """Test dropping outside film strip bounds returns False and changes nothing."""
        install_mouse_position((
            int(self.film_strip_sprite.rect.right) + 10,
            int(self.film_strip_sprite.rect.bottom) + 10,
        ))

        result = self.film_strip_sprite.on_drop_file_event(drop_file_event(self.png_path))

        assert result is False
        assert len(self.animated_sprite.animations['test_animation']) == 2

    def test_image_conversion_to_sprite_frame(self):
        """Test that a dropped image becomes a canvas-sized RGBA SpriteFrame."""
        new_frame = self.film_strip_sprite._convert_image_to_sprite_frame(str(self.png_path))

        assert new_frame is not None
        assert new_frame.get_size() == (FRAME_SIZE, FRAME_SIZE)
        # What the frame draws (a keyed or per-pixel alpha surface alike): the dropped color
        assert frame_rgba_pixels(new_frame) == {(*DROPPED_IMAGE_COLOR, OPAQUE_ALPHA)}
        assert new_frame.duration == pytest.approx(0.1)

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'FilmStripSprite: Failed to convert image'
    )
    def test_unreadable_image_is_not_dropped(self, tmp_path):
        """Test that a file with an image name but no image in it is refused."""
        broken_path = tmp_path / 'broken.png'
        broken_path.write_bytes(b'not png data')
        install_mouse_position(self.screen_position_of_frame(0))

        result = self.film_strip_sprite.on_drop_file_event(drop_file_event(broken_path))

        assert result is False
        assert len(self.animated_sprite.animations['test_animation']) == 2
