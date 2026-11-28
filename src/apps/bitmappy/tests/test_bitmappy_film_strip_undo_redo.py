#!/usr/bin/env python3
"""Test suite for film strip undo/redo functionality.

Tests complex scenarios involving:
- Multiple animation strips
- Frame creation and editing
- Frame selection switching
- Strip creation and deletion
- Mixed undo/redo operations
"""

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import RunningEditor, running_editor_manager

from bitmappy.controllers.manager import ControllerInfo, ControllerStatus
from bitmappy.history.operations import (
    CanvasOperationTracker,
    FilmStripOperationTracker,
)
from bitmappy.history.undo_redo import UndoRedoManager
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.events import ControllerButtonEvent
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

if TYPE_CHECKING:
    from bitmappy.controllers.selection import ControllerSelection

# A stand-in controller's instance id (no real device: the manager is told about it)
CONTROLLER_INSTANCE = 12


class _FilmStripCanvasInterface:
    """Mock canvas interface for film strip undo/redo tests."""

    def set_pixel_at(self, x, y, color):
        """Mock pixel setter."""
        return True


class _FilmStripCoordinator:
    """Stub coordinator so command objects don't raise AttributeError."""

    def __init__(self, scene):
        self.scene = scene

    def select_frame_without_an_undo_step(self, animation, frame):
        """Show the frame on the scene's canvas, as the real coordinator selects it.

        Returns:
            bool: True.

        """
        self.scene.canvas.show_frame(animation, frame)
        return True

    def refresh_all_film_strip_widgets(self, animation_name):
        """No-op."""

    def on_frame_inserted(self, animation_name, frame_index):
        """No-op."""

    def on_frame_removed(self, animation_name, frame_index):
        """No-op."""

    def on_sprite_loaded(self, animated_sprite):
        """No-op."""


def _film_strip_animated_sprite():
    """Build the canvas's real AnimatedSprite, matching _create_test_sprite.

    Returns:
        AnimatedSprite: One blank frame in 'strip_1', which it shows.

    """
    sprite = AnimatedSprite()
    sprite.add_animation('strip_1', [SpriteFrame(surface=pygame.Surface((32, 32)), duration=1.0)])
    sprite.frame_manager.current_animation = 'strip_1'
    sprite.frame_manager.current_frame = 0
    return sprite


class _FilmStripCanvas:
    """Mock canvas for film strip undo/redo tests."""

    def __init__(self, scene):
        self.current_animation = 'strip_1'
        self.current_frame = 0
        self.canvas_interface = _FilmStripCanvasInterface()
        self.animated_sprite = _film_strip_animated_sprite()
        self._scene = scene

    def show_frame(self, animation, frame):
        """Mock frame selection, also updates parent scene and frame manager."""
        self.current_animation = animation
        self.current_frame = frame
        # Keep scene-level state in sync for tests that check it
        self._scene.current_animation = animation
        self._scene.current_frame = frame
        # Keep frame_manager in sync so FrameAddCommand adjustments work
        self.animated_sprite.frame_manager.current_animation = animation
        self.animated_sprite.frame_manager.current_frame = frame


class _FilmStripMockScene:
    """Mock scene for film strip undo/redo tests."""

    def __init__(self):
        self.applying_undo_redo = False
        self.selection_recording_paused = False
        self.canvas = _FilmStripCanvas(scene=self)
        self.undo_redo_manager = UndoRedoManager(max_history=50)
        self.canvas_operation_tracker = CanvasOperationTracker(
            self.undo_redo_manager,
            editor=self,
        )
        self.film_strip_operation_tracker = FilmStripOperationTracker(
            self.undo_redo_manager,
            editor=self,
        )

        # Stub film_strip_coordinator so FrameAddCommand/AnimationAddCommand
        # don't raise AttributeError during undo/redo operations
        self.film_strip_coordinator = _FilmStripCoordinator(scene=self)

        # Track current state
        self.current_animation = 'strip_1'
        self.current_frame = 0
        self.animated_sprite = self._create_test_sprite()

    def _create_test_sprite(self):
        """Create a test animated sprite with initial data.

        Returns:
            object: The result.

        """
        sprite = AnimatedSprite()

        # Create initial animation with one frame
        frame1 = SpriteFrame(surface=pygame.Surface((32, 32)), duration=1.0)
        pixel_data = cast('list[tuple[int, ...]]', [(255, 0, 0)] * (32 * 32))  # Red frame
        frame1.pixels = pixel_data

        sprite._animations = {'strip_1': [frame1]}

        return sprite

    def _apply_pixel_change(self, x, y, color):
        """Mock pixel change application.

        Returns:
            object: The result.

        """
        return True

    def _add_frame(self, frame_index, animation_name, frame_data):
        """Mock frame addition.

        Returns:
            object: The result.

        """
        return True

    def _delete_frame(self, frame_index, animation_name):
        """Mock frame deletion.

        Returns:
            object: The result.

        """
        return True

    def _reorder_frame(self, old_index, new_index, animation_name):
        """Mock frame reordering.

        Returns:
            object: The result.

        """
        return True

    def _add_animation(self, animation_name, animation_data):
        """Mock animation addition.

        Returns:
            object: The result.

        """
        return True

    def _delete_animation(self, animation_name):
        """Mock animation deletion.

        Returns:
            object: The result.

        """
        return True

    def _apply_frame_selection(self, animation, frame):
        """Mock frame selection.

        Returns:
            object: The result.

        """
        self.current_animation = animation
        self.current_frame = frame
        return True

    def switch_to_frame(self, animation, frame):
        """Switch to a specific frame and track the selection."""
        self.film_strip_operation_tracker.add_frame_selection(animation, frame)

    def create_frame(self, animation, frame_index):
        """Create a new frame and track it.

        Ensures the animated sprite's frame list has enough entries so
        that ``frame_index`` is valid for both insertion and undo.
        """
        # Empty pixels: redo rebuilds a blank frame of this size
        frame_data = {
            'width': 32,
            'height': 32,
            'pixels': [],
            'duration': 1.0,
        }
        # Ensure the animation list exists and is long enough
        frame = SpriteFrame(surface=pygame.Surface((32, 32)), duration=1.0)
        if animation not in self.canvas.animated_sprite._animations:
            self.canvas.animated_sprite._animations[animation] = []
        frames_list = self.canvas.animated_sprite._animations[animation]
        # Pad with placeholder frames if needed so insert(frame_index) works
        while len(frames_list) < frame_index:
            placeholder = SpriteFrame(surface=pygame.Surface((32, 32)), duration=1.0)
            frames_list.append(placeholder)
        frames_list.insert(frame_index, frame)

        self.film_strip_operation_tracker.add_frame_added(
            frame_index,
            animation,
            frame_data,
        )

    def create_animation(self, animation_name):
        """Create a new animation and track it."""
        # Empty pixels: redo rebuilds a blank frame of this size
        animation_data = {
            'frames': [
                {
                    'width': 32,
                    'height': 32,
                    'pixels': [],
                    'duration': 1.0,
                },
            ],
            'frame_count': 1,
        }
        # Actually add the animation to the animated sprite so undo can find it
        frame = SpriteFrame(surface=pygame.Surface((32, 32)), duration=1.0)
        self.canvas.animated_sprite._animations[animation_name] = [frame]

        self.film_strip_operation_tracker.add_animation_added(
            animation_name,
            animation_data,
        )

    def edit_pixel(self, x, y, old_color, new_color):
        """Edit a pixel and track it."""
        self.canvas_operation_tracker.add_single_pixel_change(x, y, old_color, new_color)

    def undo(self):
        """Perform undo operation.

        Returns:
            object: The result.

        """
        return self.undo_redo_manager.undo()

    def redo(self):
        """Perform redo operation.

        Returns:
            object: The result.

        """
        return self.undo_redo_manager.redo()

    def get_undo_count(self):
        """Get number of operations in undo stack.

        Returns:
            object: The undo count.

        """
        return len(self.undo_redo_manager.undo_stack)

    def get_redo_count(self):
        """Get number of operations in redo stack.

        Returns:
            object: The redo count.

        """
        return len(self.undo_redo_manager.redo_stack)


class TestFilmStripUndoRedo:
    """Test film strip undo/redo functionality."""

    @pytest.fixture
    def mock_scene(self):
        """Create a mock scene for testing.

        Returns:
            object: The result.

        """
        return _FilmStripMockScene()

    def test_basic_frame_editing_and_switching(self, mock_scene):
        """Test basic frame editing and switching operations."""
        # Edit some pixels
        mock_scene.edit_pixel(10, 10, (255, 0, 0), (255, 255, 0))
        mock_scene.edit_pixel(15, 15, (255, 0, 0), (255, 255, 0))

        assert mock_scene.get_undo_count() == 2

        # Switch to different frame (should create frame selection operation)
        mock_scene.switch_to_frame('strip_1', 0)

        assert mock_scene.get_undo_count() == 3

        # Undo the frame selection
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == 2
        assert mock_scene.get_redo_count() == 1

    def test_frame_creation_and_editing(self, mock_scene):
        """Test frame creation and editing operations."""
        # Create a new frame
        mock_scene.create_frame('strip_1', 1)
        assert mock_scene.get_undo_count() == 1

        # Edit the new frame
        mock_scene.edit_pixel(20, 20, (0, 255, 0), (255, 0, 255))
        assert mock_scene.get_undo_count() == 2

        # Undo the edit
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == 1

        # Undo the frame creation
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == 0

    def test_animation_creation_and_frame_operations(self, mock_scene):
        """Test animation creation and frame operations."""
        # Create a new animation
        mock_scene.create_animation('strip_2')
        assert mock_scene.get_undo_count() == 1

        # Switch to the new animation
        mock_scene.switch_to_frame('strip_2', 0)
        assert mock_scene.get_undo_count() == 2

        # Create a frame in the new animation
        mock_scene.create_frame('strip_2', 1)
        assert mock_scene.get_undo_count() == 3

        # Edit the frame
        mock_scene.edit_pixel(25, 25, (0, 0, 255), (255, 255, 255))
        assert mock_scene.get_undo_count() == 4

    def test_complex_undo_sequence(self, mock_scene):
        """Test complex undo sequence."""
        # Create operations
        mock_scene.create_animation('strip_2')
        mock_scene.switch_to_frame('strip_2', 0)
        mock_scene.create_frame('strip_2', 1)
        mock_scene.edit_pixel(25, 25, (0, 0, 255), (255, 255, 255))

        initial_undo_count = mock_scene.get_undo_count()

        # Undo the edit
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == initial_undo_count - 1

        # Undo the frame creation
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == initial_undo_count - 2

        # Undo the animation creation
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == initial_undo_count - 3

    def test_redo_sequence(self, mock_scene):
        """Test redo sequence."""
        # Create operations
        mock_scene.create_animation('strip_2')
        mock_scene.switch_to_frame('strip_2', 0)
        mock_scene.create_frame('strip_2', 1)

        initial_undo_count = mock_scene.get_undo_count()

        # Undo all operations
        assert mock_scene.undo()
        assert mock_scene.undo()
        assert mock_scene.undo()

        assert mock_scene.get_undo_count() == initial_undo_count - 3
        assert mock_scene.get_redo_count() == 3

        # Redo all operations
        assert mock_scene.redo()
        assert mock_scene.redo()
        assert mock_scene.redo()

        assert mock_scene.get_undo_count() == initial_undo_count
        assert mock_scene.get_redo_count() == 0

    def test_mixed_operations_with_frame_switching(self, mock_scene):
        """Test mixed operations with frame switching."""
        # Create operations
        mock_scene.create_animation('strip_2')
        mock_scene.switch_to_frame('strip_2', 0)
        mock_scene.create_frame('strip_2', 1)
        mock_scene.edit_pixel(25, 25, (0, 0, 255), (255, 255, 255))

        # Switch back to strip_1
        mock_scene.switch_to_frame('strip_1', 0)

        # Create another frame in strip_1
        mock_scene.create_frame('strip_1', 2)
        mock_scene.edit_pixel(30, 30, (255, 0, 0), (0, 255, 255))

        # Switch back to strip_2
        mock_scene.switch_to_frame('strip_2', 1)
        mock_scene.edit_pixel(5, 5, (0, 0, 255), (255, 0, 0))

        # Should have many operations
        assert mock_scene.get_undo_count() > 5

    def test_edge_case_multiple_rapid_operations(self, mock_scene):
        """Test edge case with multiple rapid operations."""
        # Rapid frame creation and switching
        # Adding a frame selects it as part of the add: no selection step of its own
        mock_scene.create_frame('strip_1', 3)
        mock_scene.create_frame('strip_1', 4)
        mock_scene.edit_pixel(1, 1, (255, 0, 0), (0, 0, 0))

        # 3 operations: create_frame x2 + edit_pixel
        assert mock_scene.get_undo_count() == 3

        # Undo all operations
        for i in range(3):
            assert mock_scene.undo()
            assert mock_scene.get_undo_count() == 2 - i

    def test_animation_deletion_operations(self, mock_scene):
        """Test animation deletion operations."""
        # Create another animation
        mock_scene.create_animation('strip_3')
        mock_scene.switch_to_frame('strip_3', 0)
        mock_scene.create_frame('strip_3', 1)
        mock_scene.edit_pixel(10, 10, (0, 0, 255), (255, 255, 0))

        initial_undo_count = mock_scene.get_undo_count()

        # Undo the edit
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == initial_undo_count - 1

        # Undo the frame creation
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == initial_undo_count - 2

        # Undo the animation creation
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == initial_undo_count - 3

    def test_stress_test_many_operations(self, mock_scene):
        """Test stress test with many operations."""
        # Create many operations (adding a frame selects it without a step of its own)
        for i in range(10):
            mock_scene.create_frame('strip_1', i + 5)
            mock_scene.edit_pixel(i, i, (255, 0, 0), (i * 25, i * 25, i * 25))

        # Should have 20 operations (2 per iteration: create + edit)
        assert mock_scene.get_undo_count() == 20

        # Undo all operations
        for i in range(20):
            assert mock_scene.undo()
            assert mock_scene.get_undo_count() == 19 - i

    def test_frame_selection_undo_redo(self, mock_scene):
        """Test frame selection undo/redo specifically."""
        # Switch between frames multiple times
        mock_scene.switch_to_frame('strip_1', 0)
        mock_scene.switch_to_frame('strip_1', 0)  # Same frame, should not create operation
        mock_scene.switch_to_frame('strip_1', 1)  # Different frame, should create operation

        # Should have 2 operations (first switch and second switch)
        assert mock_scene.get_undo_count() == 2

        # Undo frame selection
        assert mock_scene.undo()
        assert mock_scene.get_undo_count() == 1

        # Redo frame selection
        assert mock_scene.redo()
        assert mock_scene.get_undo_count() == 2

    def test_operation_descriptions(self, mock_scene):
        """Test that operations have proper descriptions."""
        # Create various operations
        mock_scene.edit_pixel(10, 10, (255, 0, 0), (255, 255, 0))
        mock_scene.create_frame('strip_1', 1)
        mock_scene.create_animation('strip_2')
        mock_scene.switch_to_frame('strip_1', 1)

        # Check operation descriptions
        operations = mock_scene.undo_redo_manager.undo_stack
        assert len(operations) == 4

        # Check that descriptions are meaningful
        assert 'Pixel change' in operations[0].description
        assert 'Added frame' in operations[1].description
        assert 'Added animation' in operations[2].description
        assert 'Selected frame' in operations[3].description

    def test_undo_redo_stack_limits(self, mock_scene):
        """Test that undo/redo stacks respect size limits."""
        # Create more operations than the limit
        for i in range(60):  # More than max_history of 50
            mock_scene.edit_pixel(i, i, (255, 0, 0), (i, i, i))

        # Should be limited to max_history
        assert mock_scene.get_undo_count() == 50

        # Undo all operations
        for i in range(50):
            assert mock_scene.undo()
            assert mock_scene.get_undo_count() == 49 - i

    def test_mixed_operation_types(self, mock_scene):
        """Test mixed operation types in undo stack."""
        # Create different types of operations
        mock_scene.edit_pixel(10, 10, (255, 0, 0), (255, 255, 0))  # Canvas operation
        mock_scene.create_frame('strip_1', 1)  # Film strip operation
        mock_scene.create_animation('strip_2')  # Film strip operation

        # 3 operations: adding a frame selects it without a step of its own
        assert mock_scene.get_undo_count() == 3

        # Undo all operations
        for i in range(3):
            assert mock_scene.undo()
            assert mock_scene.get_undo_count() == 2 - i


# One film strip action is one undo step: one Ctrl+Z takes the editor back to where it was before
# the action, and one redo brings the action back (bugs/2026-11-26-adding-an-animation-took-two-
# undos.md). Each action runs in the real editor through what the user does: a click on a film
# strip's tab or frame, a file dropped on a film strip, or the call a confirmation dialog makes
# when the user confirms.

# The color of the picture dropped on a film strip: no frame of a new canvas has it
DROPPED_PICTURE_COLOR = (200, 40, 90)


class _UndoingEditor(RunningEditor):
    """The running editor with the film strip clicks and drops and the undo and redo keys."""

    # Where a dropped picture is written (the test's temporary directory)
    files_directory: Path

    def click(self, position: tuple[int, int]) -> None:
        """Click the left mouse button at a screen position, then let the editor settle."""
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))
        self.settle()

    def press_with_control(self, key: int) -> None:
        """Press a key with Control held (Ctrl+Z undoes, Ctrl+Y redoes), then settle."""
        held = {
            'key': key,
            'mod': pygame.KMOD_LCTRL,
            'unicode': pygame.key.name(key),
            'scancode': 0,
        }
        self.run_frame(
            pygame.event.Event(pygame.KEYDOWN, **held), pygame.event.Event(pygame.KEYUP, **held)
        )
        self.settle()

    def click_tab(self, *, animation: str, tab_class_name: str) -> None:
        """Click a film strip's tab: FilmStripTab adds an animation, FilmTabWidget a frame."""
        sprite = self.strip_sprite(animation)
        (tab,) = [
            tab
            for tab in sprite.film_strip_widget.film_tabs
            if type(tab).__name__ == tab_class_name
        ][:1]
        self.click((sprite.rect.x + tab.rect.centerx, sprite.rect.y + tab.rect.centery))

    def click_frame(self, *, animation: str, frame: int) -> None:
        """Click a frame's thumbnail in its film strip."""
        self.click(self.frame_position(animation=animation, frame=frame))

    def drop_picture(self, position: tuple[int, int]) -> None:
        """Drop a PNG the canvas's size, of one color, at a screen position, then settle."""
        picture = self.write_picture(
            self.files_directory / 'dropped.png', color=DROPPED_PICTURE_COLOR
        )
        self.drop_file_at(picture, position=position)

    def undo_steps(self) -> int:
        """Every step undo can take: the global stack and every frame's own stack.

        Returns:
            int: The count.

        """
        undo_redo = self.scene.undo_redo_manager
        return len(undo_redo.undo_stack) + sum(
            len(stack) for stack in undo_redo.frame_undo_stacks.values()
        )

    def state(self) -> tuple[dict[str, tuple[str, ...]], tuple[str, int]]:
        """What one undo must restore: every frame's pixels, by animation, and the selection.

        Returns:
            tuple: Each animation's frames, in order, as digests of their pixels, and the
            editor's selected (animation, frame).

        """
        frames_by_animation = {
            name: tuple(
                hashlib.sha256(repr(frame.get_pixel_data()).encode()).hexdigest()
                for frame in frames
            )
            for name, frames in self.scene.canvas.animated_sprite._animations.items()
        }
        return frames_by_animation, (self.scene.selected_animation, self.scene.selected_frame)


def _add_animation(editor: _UndoingEditor) -> None:
    editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')


def _add_frame(editor: _UndoingEditor) -> None:
    editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')


def _delete_animation(editor: _UndoingEditor) -> None:
    # What the delete confirmation dialog calls when the user confirms
    editor.scene.film_strip_coordinator._delete_animation('strip_2', confirmed=True)
    editor.settle()


def _delete_frame(editor: _UndoingEditor) -> None:
    # What the delete confirmation dialog calls when the user confirms
    editor.strip_sprite('strip_1').film_strip_widget._remove_frame('strip_1', 1)
    editor.settle()


def _rename_animation(editor: _UndoingEditor) -> None:
    editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'walk')
    editor.settle()


def _click_the_other_frame(editor: _UndoingEditor) -> None:
    # The added frame is selected; click the one beside it
    selected = editor.scene.selected_frame
    editor.click_frame(animation='strip_1', frame=1 - selected)


def _drop_a_picture_on_the_strip(editor: _UndoingEditor) -> None:
    # Off the frames: the picture is added as a new frame
    editor.drop_picture(editor.strip_position_off_the_frames('strip_1'))


def _drop_a_picture_on_the_selected_frame(editor: _UndoingEditor) -> None:
    # On a frame's thumbnail: the picture replaces that frame's pixels
    editor.drop_picture(editor.frame_position(animation='strip_1', frame=0))


def _nothing(editor: _UndoingEditor) -> None:
    """No setup: the action works on the editor as it starts."""


FILM_STRIP_ACTIONS = [
    pytest.param(_nothing, _add_animation, id='add animation'),
    pytest.param(
        _add_animation,
        _delete_animation,
        id='delete animation',
    ),
    pytest.param(_nothing, _add_frame, id='add frame'),
    pytest.param(_add_frame, _delete_frame, id='delete frame'),
    pytest.param(_nothing, _rename_animation, id='rename animation'),
    pytest.param(
        _add_frame,
        _click_the_other_frame,
        id='click a frame',
    ),
    pytest.param(
        _nothing,
        _drop_a_picture_on_the_strip,
        id='drop a picture on the strip',
    ),
    # Its step is on the frame's own history
    pytest.param(
        _nothing, _drop_a_picture_on_the_selected_frame, id='drop a picture on the selected frame'
    ),
]


class TestOneFilmStripActionIsOneUndoStep:
    """Each film strip action pushes one undo step; one undo reverts it and one redo repeats it."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('setup', 'action'), FILM_STRIP_ACTIONS)
    def test_one_undo_takes_the_editor_back_and_one_redo_repeats_the_action(
        self, setup, action, tmp_path
    ):
        """Before the action, after it, after one Ctrl+Z and after one Ctrl+Y."""
        with running_editor_manager() as manager:
            editor = _UndoingEditor(manager)
            editor.files_directory = tmp_path
            editor.settle()
            setup(editor)
            steps_before, state_before = editor.undo_steps(), editor.state()

            action(editor)
            state_after = editor.state()

            assert state_after != state_before
            assert editor.undo_steps() == steps_before + 1
            editor.press_with_control(pygame.K_z)
            assert editor.state() == state_before
            assert editor.undo_steps() == steps_before
            editor.press_with_control(pygame.K_y)
            assert editor.state() == state_after
            assert editor.undo_steps() == steps_before + 1

    @pytest.mark.draws_frames
    def test_the_editor_starts_with_nothing_to_undo(self):
        """Selecting the first frame at start-up is not a step: Ctrl+Z at launch does nothing."""
        with running_editor_manager() as manager:
            editor = _UndoingEditor(manager)
            editor.settle()

            assert editor.undo_steps() == 0


# A frame's own history (a paint, a pan, a paste on it) belongs to the frame, not to its place in
# the film strip: inserting, deleting, moving frames or renaming the animation never hands one
# frame's history to another (bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md).
# The sprite is flame.toml, whose frames differ, so a paint undone onto the wrong frame shows.

FLAME = (
    Path(__file__).parents[1]
    / 'src'
    / 'bitmappy'
    / 'resources'
    / 'sprites'
    / 'flame.8-bit+.sprite.gg.toml'
)
# The paint color: no frame of flame.toml has it
PAINT_COLOR = (1, 2, 3)


class _PaintingEditor(_UndoingEditor):
    """The undoing editor that also paints one pixel and inserts a frame before the first."""

    # The animation and the pixel painted (one where frames 1 and 2 differ)
    animation: str
    pixel: int

    def paint_pixel(self) -> None:
        """Paint the chosen pixel of the selected frame with PAINT_COLOR, by clicking the canvas."""
        self.scene.apply_color(
            red=PAINT_COLOR[0], green=PAINT_COLOR[1], blue=PAINT_COLOR[2], alpha=255
        )
        canvas = self.scene.canvas
        column, row = self.pixel % canvas.pixels_across, self.pixel // canvas.pixels_across
        self.click((
            canvas.rect.x + column * canvas.pixel_width + canvas.pixel_width // 2,
            canvas.rect.y + row * canvas.pixel_height + canvas.pixel_height // 2,
        ))

    def insert_frame_before_the_first(self) -> None:
        """Click the tab before the strip's first frame (a blank frame goes in at 0)."""
        sprite = self.strip_sprite(self.animation)
        (tab,) = [
            tab
            for tab in sprite.film_strip_widget.film_tabs
            if type(tab).__name__ == 'FilmTabWidget' and tab.insertion_type == 'before'
        ]
        self.click((sprite.rect.x + tab.rect.centerx, sprite.rect.y + tab.rect.centery))

    def frames(self, animation: str | None = None) -> list[SpriteFrame]:
        """An animation's frames, in order (the live objects): the painted one by default.

        Returns:
            list[SpriteFrame]: The frames.

        """
        return self.scene.canvas.animated_sprite._animations[animation or self.animation]

    def painted(self, frame: SpriteFrame) -> bool:
        """Whether a frame has the paint at the chosen pixel.

        Returns:
            bool: True when it does.

        """
        return tuple(frame.get_pixel_data()[self.pixel])[:3] == PAINT_COLOR


@pytest.fixture
def middle_frame_painted(tmp_path):
    """flame.toml open, its frame 1 painted at a pixel where frames 1 and 2 differ.

    Yields:
        tuple: The editor, the painted frame and the frame after it.

    """
    with running_editor_manager() as manager:
        editor = _PaintingEditor(manager)
        editor.files_directory = tmp_path
        editor.settle()
        editor.scene.load_opened_file(FLAME)
        editor.settle()
        editor.animation = next(iter(editor.scene.canvas.animated_sprite._animations))
        one, two = editor.frames()[1].get_pixel_data(), editor.frames()[2].get_pixel_data()
        editor.pixel = next(index for index, (a, b) in enumerate(zip(one, two)) if a != b)
        editor.click_frame(animation=editor.animation, frame=1)
        editor.paint_pixel()
        painted, after = editor.frames()[1], editor.frames()[2]
        assert editor.painted(painted)
        assert not editor.painted(after)
        yield editor, painted, after


# A sprite of four animations, so one can be deleted (the last never is)
GHOSTY = FLAME.with_name('ghosty.8-bit+.sprite.gg.toml')


@pytest.fixture
def second_animation_painted(tmp_path):
    """ghosty.toml open, the first frame of its second animation painted at a visible pixel.

    Yields:
        tuple: The editor and the painted frame.

    """
    with running_editor_manager() as manager:
        editor = _PaintingEditor(manager)
        editor.files_directory = tmp_path
        editor.settle()
        editor.scene.load_opened_file(GHOSTY)
        editor.settle()
        editor.animation = list(editor.scene.canvas.animated_sprite._animations)[1]
        painted = editor.frames()[0]
        editor.pixel = next(
            index
            for index, pixel in enumerate(painted.get_pixel_data())
            if tuple(pixel) != TRANSPARENCY_KEY_COLOR
        )
        editor.click_frame(animation=editor.animation, frame=0)
        editor.paint_pixel()
        assert editor.painted(painted)
        yield editor, painted


def _delete_the_animation(editor: _PaintingEditor) -> None:
    # What the delete confirmation dialog calls when the user confirms
    editor.scene.film_strip_coordinator._delete_animation(editor.animation, confirmed=True)
    editor.settle()


def _delete_frame_one(editor: _PaintingEditor) -> None:
    # What the delete confirmation dialog calls when the user confirms
    editor.strip_sprite(editor.animation).film_strip_widget._remove_frame(editor.animation, 1)
    editor.settle()


class TestAControllersSelectionFollowsItsFrame:
    """A controller's selected frame is a frame: an insert or delete before it leaves it there.

    bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md's sweep: controller
    selections were kept by index, so after an insert a controller was on the frame before.
    """

    @staticmethod
    def _controller_on_frame_one(editor: _PaintingEditor) -> ControllerSelection:
        """Connect a controller and press B through the editor's handler, then select frame 1.

        Returns:
            ControllerSelection: The selection the editor made for it.

        """
        manager = editor.scene.multi_controller_manager
        manager.controllers[CONTROLLER_INSTANCE] = ControllerInfo(
            controller_id=0, instance_id=CONTROLLER_INSTANCE, status=ControllerStatus.CONNECTED
        )
        manager.last_scan_time = 0.0
        editor.scene.controller_handler.on_controller_button_down_event(
            ControllerButtonEvent(
                pygame.CONTROLLERBUTTONDOWN,
                instance_id=CONTROLLER_INSTANCE,
                button=pygame.CONTROLLER_BUTTON_B,
            )
        )
        selection = editor.scene.controller_selections[0]
        selection.set_selection(editor.animation, 1)
        return selection

    @pytest.mark.draws_frames
    def test_an_insert_before_the_controllers_frame_keeps_it_on_that_frame(
        self, middle_frame_painted
    ):
        editor, painted, _after = middle_frame_painted
        selection = self._controller_on_frame_one(editor)

        editor.insert_frame_before_the_first()

        assert editor.frames()[selection.get_frame()] is painted

    @pytest.mark.draws_frames
    def test_a_delete_before_the_controllers_frame_keeps_it_on_that_frame(
        self, middle_frame_painted
    ):
        editor, _painted, after = middle_frame_painted
        selection = self._controller_on_frame_one(editor)
        selection.set_selection(editor.animation, 2)

        editor.strip_sprite(editor.animation).film_strip_widget._remove_frame(editor.animation, 0)
        editor.settle()

        assert editor.frames()[selection.get_frame()] is after


class TestAnAnimationsFramesComeBackWithTheirHistory:
    """Undoing an animation's delete puts back its frames themselves, with their own histories.

    The sweep in bugs/2026-11-27-a-frames-undo-history-stayed-at-its-position.md: the undo
    rebuilt the frames from their pixels as new objects, so a frame's own undo steps (kept by
    the frame) did not come back with it.
    """

    @pytest.mark.draws_frames
    def test_the_restored_frame_is_the_deleted_one_and_its_paint_can_be_undone(
        self, second_animation_painted
    ):
        editor, painted = second_animation_painted

        _delete_the_animation(editor)
        editor.press_with_control(pygame.K_z)

        assert editor.frames()[0] is painted
        editor.click_frame(animation=editor.animation, frame=0)
        editor.press_with_control(pygame.K_z)
        assert not editor.painted(painted)

    @pytest.mark.draws_frames
    def test_a_redo_and_another_undo_still_bring_back_the_same_frame(
        self, second_animation_painted
    ):
        editor, painted = second_animation_painted

        _delete_the_animation(editor)
        editor.press_with_control(pygame.K_z)
        editor.press_with_control(pygame.K_y)
        assert editor.animation not in editor.scene.canvas.animated_sprite._animations
        editor.press_with_control(pygame.K_z)

        assert editor.frames()[0] is painted


class TestAFramesOwnHistoryFollowsTheFrame:
    """A paint is undone on the frame it was made on, wherever that frame is now."""

    @pytest.mark.draws_frames
    def test_deleting_the_painted_frame_hands_its_paint_to_no_other_frame(
        self, middle_frame_painted
    ):
        """Delete frame 1, select the frame now at 1 and Ctrl+Z: it is not given frame 1's undo.

        That frame has nothing of its own to undo, so the Ctrl+Z undoes the click, and the next
        the delete; the restored frame keeps its own history, so a Ctrl+Z on it takes its paint
        back.
        """
        editor, painted, after = middle_frame_painted
        after_before = list(after.get_pixel_data())

        _delete_frame_one(editor)
        editor.click_frame(animation=editor.animation, frame=1)
        assert editor.frames()[1] is after
        editor.press_with_control(pygame.K_z)

        assert list(after.get_pixel_data()) == after_before
        editor.press_with_control(pygame.K_z)
        assert editor.frames()[1] is painted
        assert editor.painted(painted)
        editor.click_frame(animation=editor.animation, frame=1)
        editor.press_with_control(pygame.K_z)
        assert not editor.painted(painted)
        assert list(after.get_pixel_data()) == after_before

    @pytest.mark.draws_frames
    def test_a_frame_inserted_before_the_painted_one_takes_none_of_its_undo(
        self, middle_frame_painted
    ):
        """Insert a frame at 0: the frame now at 1 (the old frame 0) has nothing to undo.

        The painted frame, now at 2, still has its paint to undo.
        """
        editor, painted, _after = middle_frame_painted
        editor.insert_frame_before_the_first()
        assert editor.frames()[2] is painted

        editor.click_frame(animation=editor.animation, frame=1)
        assert not editor.scene.undo_redo_manager.can_undo_frame(editor.animation, 1)
        editor.click_frame(animation=editor.animation, frame=2)
        editor.press_with_control(pygame.K_z)

        assert not editor.painted(painted)

    @pytest.mark.draws_frames
    def test_a_moved_frame_keeps_its_paint_to_undo(self, middle_frame_painted):
        """Move the painted frame to 0 (the editor's frame move): Ctrl+Z on it there undoes it."""
        from bitmappy.history.commands import FrameReorderCommand

        editor, painted, _after = middle_frame_painted
        assert FrameReorderCommand(editor.scene, 1, 0, editor.animation).execute()
        editor.settle()
        assert editor.frames()[0] is painted

        editor.click_frame(animation=editor.animation, frame=1)
        assert not editor.scene.undo_redo_manager.can_undo_frame(editor.animation, 1)
        editor.click_frame(animation=editor.animation, frame=0)
        editor.press_with_control(pygame.K_z)

        assert not editor.painted(painted)

    @pytest.mark.draws_frames
    def test_renaming_the_animation_keeps_its_frames_paint_to_undo(self, middle_frame_painted):
        """Rename the animation: Ctrl+Z on the painted frame under its new name undoes it."""
        editor, painted, _after = middle_frame_painted
        editor.scene.film_strip_coordinator.on_animation_rename(editor.animation, 'renamed')
        editor.settle()
        editor.click_frame(animation='renamed', frame=1)

        editor.press_with_control(pygame.K_z)

        assert not editor.painted(painted)

    @pytest.mark.draws_frames
    def test_the_restored_frames_undone_paint_shows_on_the_screen(self, middle_frame_painted):
        """Delete frame 1, undo the delete, select it and Ctrl+Z: the screen shows the old color."""
        editor, painted, _after = middle_frame_painted
        _delete_frame_one(editor)
        editor.press_with_control(pygame.K_z)
        editor.click_frame(animation=editor.animation, frame=1)
        canvas = editor.scene.canvas
        column, row = editor.pixel % canvas.pixels_across, editor.pixel // canvas.pixels_across
        cell = (column * canvas.pixel_width + 1, row * canvas.pixel_height + 1)
        assert editor.canvas_screen_rgb(x=cell[0], y=cell[1]) == PAINT_COLOR

        editor.press_with_control(pygame.K_z)

        assert editor.canvas_screen_rgb(x=cell[0], y=cell[1]) != PAINT_COLOR
        assert not editor.painted(painted)
