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
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import write_sprite_of_colored_animations
from src.apps.bitmappy.tests.running_editor_support import (
    PAD_EDITOR_INPUT_MODE,
    UndoingEditor,
    running_editor_with_posted_input,
    stand_in_pad,
)

from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from tests.running_game_support import pad_button

if TYPE_CHECKING:
    from bitmappy.controllers.selection import ControllerSelection
    from glitchygames.sprites.animated import SpriteFrame

# A stand-in pad's instance id (plugged in from the run's start)
CONTROLLER_INSTANCE = 12


# One film strip action is one undo step: one Ctrl+Z takes the editor back to where it was before
# the action, and one redo brings the action back, as
# bugs/2026-11-26-adding-an-animation-took-two-undos.md records. Each action runs in the real editor
# through what the user does: a click on a film strip's tab or frame, a file dropped on a film
# strip, or the call a confirmation dialog makes when the user confirms.

# The color of the picture dropped on a film strip: no frame of a new canvas has it
DROPPED_PICTURE_COLOR = (200, 40, 90)


class _UndoingEditor(UndoingEditor):
    """The undoing editor that also drops pictures on the film strip."""

    # Where a dropped picture is written (the test's temporary directory)
    files_directory: Path

    def drop_picture(self, position: tuple[int, int]) -> None:
        """Drop a PNG the canvas's size, of one color, at a screen position, then settle."""
        picture = self.write_picture(
            self.files_directory / 'dropped.png', color=DROPPED_PICTURE_COLOR
        )
        self.drop_file_at(picture, position=position)


def _add_animation(editor: _UndoingEditor) -> None:
    editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')


def _add_frame(editor: _UndoingEditor) -> None:
    editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')


def _delete_animation(editor: _UndoingEditor) -> None:
    # What the delete confirmation dialog calls when the user confirms
    editor.scene.film_strip_coordinator.delete_animation('strip_2', confirmed=True)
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
        with running_editor_with_posted_input(_UndoingEditor) as editor:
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
        with running_editor_with_posted_input(_UndoingEditor) as editor:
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
# More Ctrl+Z presses than any of these tests makes steps (clicks, the action, the paint)
UNDO_PRESSES_ENOUGH = 10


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
        return self.scene.canvas.animated_sprite.animation_data[animation or self.animation]

    def undo_until_unpainted(self, frame: SpriteFrame) -> None:
        """Press Ctrl+Z until the frame's paint is undone (undo walks back over later steps).

        Raises:
            AssertionError: The paint was still there after more presses than there are steps.

        """
        for _ in range(UNDO_PRESSES_ENOUGH):
            if not self.painted(frame):
                return
            self.press_with_control(pygame.K_z)
        if self.painted(frame):
            msg = 'Ctrl+Z never undid the paint on its frame'
            raise AssertionError(msg)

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
    # A stand-in pad is plugged in from the start, for the tests a controller selects in
    with running_editor_with_posted_input(
        _PaintingEditor,
        descriptors=[stand_in_pad(CONTROLLER_INSTANCE)],
        input_mode=PAD_EDITOR_INPUT_MODE,
    ) as editor:
        editor.files_directory = tmp_path
        editor.settle()
        editor.scene.load_opened_file(FLAME)
        editor.settle()
        editor.animation = next(iter(editor.scene.canvas.animated_sprite.animation_data))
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
    with running_editor_with_posted_input(_PaintingEditor) as editor:
        editor.files_directory = tmp_path
        editor.settle()
        editor.scene.load_opened_file(GHOSTY)
        editor.settle()
        editor.animation = list(editor.scene.canvas.animated_sprite.animation_data)[1]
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
    editor.scene.film_strip_coordinator.delete_animation(editor.animation, confirmed=True)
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
        """Press and let go of the plugged-in pad's B, posted as a player's, then select frame 1.

        Returns:
            ControllerSelection: The selection the editor made for it.

        """
        # The press's scan finds the pad and gives it slot 0
        editor.run_frame(
            pad_button(
                input_mode=PAD_EDITOR_INPUT_MODE,
                pad=stand_in_pad(CONTROLLER_INSTANCE),
                button=pygame.CONTROLLER_BUTTON_B,
                pressed=True,
            ),
            pad_button(
                input_mode=PAD_EDITOR_INPUT_MODE,
                pad=stand_in_pad(CONTROLLER_INSTANCE),
                button=pygame.CONTROLLER_BUTTON_B,
                pressed=False,
            ),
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
        assert editor.animation not in editor.scene.canvas.animated_sprite.animation_data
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

        # Undo walks back over the clicks and the insert to the paint, on the painted frame
        editor.undo_until_unpainted(painted)

    @pytest.mark.draws_frames
    def test_a_moved_frame_keeps_its_paint_to_undo(self, middle_frame_painted):
        """Move the painted frame to 0 (the editor's frame move): undo reaches its paint there."""
        from bitmappy.history.commands import FrameReorderCommand

        editor, painted, _after = middle_frame_painted
        assert FrameReorderCommand(editor.scene, 1, 0, editor.animation).execute()
        editor.settle()
        assert editor.frames()[0] is painted

        editor.click_frame(animation=editor.animation, frame=1)
        assert not editor.scene.undo_redo_manager.can_undo_frame(editor.animation, 1)
        editor.click_frame(animation=editor.animation, frame=0)

        editor.undo_until_unpainted(painted)

    @pytest.mark.draws_frames
    def test_renaming_the_animation_keeps_its_frames_paint_to_undo(self, middle_frame_painted):
        """Rename the animation: undoing still reaches the painted frame's paint."""
        editor, painted, _after = middle_frame_painted
        editor.scene.film_strip_coordinator.on_animation_rename(editor.animation, 'renamed')
        editor.settle()
        editor.click_frame(animation='renamed', frame=1)

        editor.undo_until_unpainted(painted)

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


# A new animation's film strip shows the sprite's own frame list, as a loaded animation's does:
# a frame added through the strip is in the sprite, the saved file and the undo history
# (bugs/2026-12-16-a-new-animations-added-frames-were-only-in-its-film-strip.md).


def _saved_frame_counts(editor: _UndoingEditor, path: Path) -> dict[str, int]:
    """Save the sprite as the editor does and read how many frames each animation has there.

    Returns:
        dict[str, int]: Frame count by animation name, from the saved file.

    """
    editor.scene.canvas.on_save_file_event(str(path))
    document = tomllib.loads(path.read_text(encoding='utf-8'))
    return {animation['namespace']: len(animation['frame']) for animation in document['animation']}


class TestANewAnimationsStripSharesTheSpritesFrames:
    """The strip of an animation made with the add-animation tab edits the sprite's frames."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('renamed', [False, True], ids=['as created', 'renamed'])
    def test_a_frame_added_through_the_strip_is_in_the_sprite_and_the_saved_file(
        self, renamed, tmp_path
    ):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
            name = 'strip_2'
            if renamed:
                editor.scene.film_strip_coordinator.on_animation_rename('strip_2', 'walk')
                editor.settle()
                name = 'walk'

            editor.click_tab(animation=name, tab_class_name='FilmTabWidget')

            sprite_frames = editor.scene.canvas.animated_sprite.animation_data[name]
            strip_frames = editor.strip_sprite(
                name
            ).film_strip_widget.animated_sprite.animation_data[name]
            assert len(sprite_frames) == 2
            assert strip_frames is sprite_frames
            assert _saved_frame_counts(editor, tmp_path / 'saved.toml')[name] == 2

    @pytest.mark.draws_frames
    def test_undo_takes_the_added_frame_out_and_every_older_step_is_still_reachable(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.paint(x=0, y=0, color=(200, 20, 20))
            state_before_the_animation = editor.state()
            editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
            editor.click_tab(animation='strip_2', tab_class_name='FilmTabWidget')

            editor.press_with_control(pygame.K_z)
            assert len(editor.scene.canvas.animated_sprite.animation_data['strip_2']) == 1
            editor.press_with_control(pygame.K_z)
            assert 'strip_2' not in editor.scene.canvas.animated_sprite.animation_data
            editor.press_with_control(pygame.K_z)
            assert editor.state() != state_before_the_animation
            editor.press_with_control(pygame.K_y)
            assert editor.state() == state_before_the_animation


# Ctrl+V changes a frame's pixels, so its film strip picture is drawn again at once, as a painted
# pixel's is (bugs/2026-12-16-pasting-a-frame-left-its-film-strip-picture-stale.md).


class TestPastingAFrameRefreshesItsFilmStripPicture:
    """The thumbnail shows the pasted pixels in the frame of the paste, not at the next redraw."""

    @staticmethod
    def _thumbnail_digest(editor: _UndoingEditor, *, animation: str, frame: int) -> str:
        screen = required(pygame.display.get_surface(), what='the display surface')
        sprite = editor.strip_sprite(animation)
        rect = sprite.film_strip_widget.frame_layouts[animation, frame]
        area = rect.move(sprite.rect.topleft).clip(screen.get_rect())
        return hashlib.sha256(pygame.image.tobytes(screen.subsurface(area), 'RGB')).hexdigest()

    @pytest.mark.draws_frames
    def test_the_pasted_frames_thumbnail_is_drawn_with_the_pasted_pixels(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.paint(x=3, y=3, color=(200, 20, 20))
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            editor.click_frame(animation='strip_1', frame=0)
            editor.press_with_control(pygame.K_c)
            editor.click_frame(animation='strip_1', frame=1)

            editor.press_with_control(pygame.K_v)

            pasted = self._thumbnail_digest(editor, animation='strip_1', frame=1)
            # What the strip draws once something else makes it redraw (a click on another frame)
            editor.click_frame(animation='strip_1', frame=0)
            editor.click_frame(animation='strip_1', frame=1)
            assert pasted == self._thumbnail_digest(editor, animation='strip_1', frame=1)

    @pytest.mark.draws_frames
    def test_the_previews_frame_durations_follow_a_paste_and_its_undo_and_redo(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
            strip_1 = editor.strip_sprite('strip_1').film_strip_widget
            copied_duration = editor.scene.canvas.animated_sprite.animation_data['strip_2'][
                0
            ].duration
            replaced_duration = strip_1.preview_frame_durations['strip_1'][0]
            assert copied_duration != replaced_duration
            editor.click_frame(animation='strip_2', frame=0)
            editor.press_with_control(pygame.K_c)
            editor.click_frame(animation='strip_1', frame=0)

            editor.press_with_control(pygame.K_v)
            assert strip_1.preview_frame_durations['strip_1'] == [copied_duration]

            editor.press_with_control(pygame.K_z)
            assert strip_1.preview_frame_durations['strip_1'] == [replaced_duration]

            editor.press_with_control(pygame.K_y)
            assert strip_1.preview_frame_durations['strip_1'] == [copied_duration]


class TestARenameMovesWhatIsKeptUnderTheName:
    """A rename, its undo and its redo move every piece of name-keyed state with the animation.

    The one place is ``FilmStripCoordinator._move_name_keyed_state``; the list of what it moves
    is in bugs/2026-12-16-a-renamed-animation-left-its-name-keyed-state-behind.md.
    """

    NEW_NAME = 'renamed'

    @staticmethod
    def _renamed_editor_steps(editor: _UndoingEditor):
        """Rename strip_1, then undo, then redo it: yields after each, with the name it has.

        Yields:
            str: The animation's name at that point (renamed, strip_1, renamed).
        """
        editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'renamed')
        editor.settle()
        yield 'renamed'
        editor.press_with_control(pygame.K_z)
        yield 'strip_1'
        editor.press_with_control(pygame.K_y)
        yield 'renamed'

    @pytest.mark.draws_frames
    def test_a_playing_preview_keeps_its_place_and_keeps_playing(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            editor.strip_sprite('strip_1').film_strip_widget.update_animations(0.25)
            played = 0.25

            for name in self._renamed_editor_steps(editor):
                widget = editor.strip_sprite(name).film_strip_widget
                other = 'strip_1' if name == 'renamed' else 'renamed'
                assert widget.preview_animation_times[name] == pytest.approx(played)
                assert widget.preview_frame_durations[name] == [0.5, 0.5]
                assert widget.preview_animation_speeds[name] == 1.0
                assert other not in widget.preview_animation_times
                assert other not in widget.preview_animation_speeds
                assert other not in widget.preview_frame_durations
                widget.update_animations(0.5)
                played = (played + 0.5) % 1.0
                assert widget.preview_animation_times[name] == pytest.approx(played)
                assert widget.animation.get_current_preview_frame(name) == (
                    0 if played <= 0.5 else 1
                )

    @pytest.mark.draws_frames
    def test_an_onion_mark_stays_on_its_frame(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            onion = get_onion_skinning_manager()
            onion.toggle_global_onion_skinning()
            onion.toggle_frame_onion_skinning('strip_1', 1)

            for name in self._renamed_editor_steps(editor):
                other = 'strip_1' if name == 'renamed' else 'renamed'
                assert onion.is_frame_onion_skinned(name, 1)
                assert not onion.is_frame_onion_skinned(name, 0)
                assert not onion.is_frame_onion_skinned(other, 1)
                assert other not in onion.onion_skinning_enabled

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('presses', 'name'),
        [
            pytest.param([], 'renamed', id='after the rename'),
            pytest.param([pygame.K_z], 'strip_1', id='after its undo'),
            pytest.param([pygame.K_z, pygame.K_y], 'renamed', id='after its redo'),
        ],
    )
    def test_a_controllers_selection_and_its_a_press_follow_the_animation(self, presses, name):
        """A pad's selection follows a renamed animation through undo and redo; so does its A.

        The real editor on a stand-in pad, every press posted as a player's input
        (``post_input_event``) and delivered by the engine's own frame (``process_events``).
        """
        with running_editor_with_posted_input(
            _UndoingEditor,
            descriptors=[stand_in_pad(CONTROLLER_INSTANCE)],
            input_mode=PAD_EDITOR_INPUT_MODE,
        ) as editor:
            editor.settle()
            # The first press finds the pad and gives it slot 0 (B undoes: nothing is done yet)
            editor.run_frame(
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=stand_in_pad(CONTROLLER_INSTANCE),
                    button=pygame.CONTROLLER_BUTTON_B,
                    pressed=True,
                ),
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=stand_in_pad(CONTROLLER_INSTANCE),
                    button=pygame.CONTROLLER_BUTTON_B,
                    pressed=False,
                ),
            )
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            selection = editor.scene.controller_selections[0]
            selection.set_selection('strip_1', 1)
            editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'renamed')
            editor.settle()
            for key in presses:
                editor.press_with_control(key)

            assert selection.get_selection() == (name, 1)
            # The editor is on the animation's first frame; the pad's A press shows its frame
            with editor.scene.selection_not_recorded():
                editor.click_frame(animation=name, frame=0)
            assert (editor.scene.selected_animation, editor.scene.selected_frame) == (name, 0)
            editor.run_frame(
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=stand_in_pad(CONTROLLER_INSTANCE),
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=True,
                ),
                pad_button(
                    input_mode=PAD_EDITOR_INPUT_MODE,
                    pad=stand_in_pad(CONTROLLER_INSTANCE),
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=False,
                ),
            )
            editor.settle()
            assert (editor.scene.selected_animation, editor.scene.selected_frame) == (name, 1)


# A film strip's frame counters ("1/2") count its own animation's frames, selected or not
# (bugs/2026-12-16-a-strip-after-a-delete-counted-its-frames-as-one.md).


class TestAnUnselectedStripShowsItsOwnFrameCount:
    """The counters on a strip's thumbnails do not depend on which strip is selected."""

    @pytest.mark.draws_frames
    def test_a_delete_elsewhere_leaves_the_strips_counters_as_they_were(self, mocker):
        from bitmappy import film_strip_rendering

        counters: list[str] = []

        def recording_font(size: int):
            font = mocker.Mock()

            def render(text: str, **_kwargs: object) -> pygame.Surface:
                counters.append(text)
                return pygame.Surface((1, 1))

            font.render.side_effect = render
            return font

        mocker.patch.object(film_strip_rendering, '_counter_font', side_effect=recording_font)
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
            editor.click_tab(animation='strip_2', tab_class_name='FilmStripTab')
            editor.click_tab(animation='strip_2', tab_class_name='FilmTabWidget')
            # The deleted animation's selected frame is its second: the delete selects the frame
            # before it in the first animation, by the path that blanks the other strips
            editor.click_tab(animation='strip_2', tab_class_name='FilmStripTab')
            editor.click_tab(animation='strip_4', tab_class_name='FilmTabWidget')

            editor.scene.film_strip_coordinator.delete_animation('strip_4', confirmed=True)

            # strip_2 has two frames and is not the selected strip (strip_1 is): after the delete
            # its widget has no current animation of its own
            assert editor.scene.selected_animation == 'strip_1'
            strip = editor.strip_sprite('strip_2').film_strip_widget
            assert not strip.current_animation
            frames = strip.animated_sprite.animation_data['strip_2']
            counters.clear()
            for index, frame in enumerate(frames):
                strip.renderer.render_frame_thumbnail(
                    frame, frame_index=index, animation_name='strip_2'
                )
            assert counters == ['1/2', '2/2']


def _every_strip_shares_the_sprites_frames(editor: _UndoingEditor) -> bool:
    sprite_frames = editor.scene.canvas.animated_sprite.animation_data
    return set(editor.scene.film_strip_sprites) == set(sprite_frames) and all(
        strip.film_strip_widget.animated_sprite.animation_data[name] is sprite_frames[name]
        for name, strip in editor.scene.film_strip_sprites.items()
    )


class TestEveryFilmStripSharesItsSpritesFrames:
    """The sweep behind the new-animation bug: no way of building or refreshing strips copies."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'action',
        [
            pytest.param(lambda editor: None, id='at start'),
            pytest.param(
                lambda editor: editor.scene.load_opened_file(FLAME), id='a file opened (Load, AI)'
            ),
            pytest.param(
                lambda editor: editor.drop_picture(editor.strip_position_off_the_frames('strip_1')),
                id='a picture dropped on a strip',
            ),
            pytest.param(_add_animation, id='an animation added'),
            pytest.param(_rename_animation, id='an animation renamed'),
        ],
    )
    def test_after_the_action_and_its_undo_and_redo(self, action, tmp_path):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.files_directory = tmp_path
            editor.settle()
            action(editor)
            editor.settle()
            assert _every_strip_shares_the_sprites_frames(editor)

            editor.press_with_control(pygame.K_z)
            assert _every_strip_shares_the_sprites_frames(editor)
            editor.press_with_control(pygame.K_y)
            assert _every_strip_shares_the_sprites_frames(editor)


def _animation_order_is_the_animations_order(editor: _UndoingEditor) -> bool:
    sprite = editor.scene.canvas.animated_sprite
    return sprite.animation_order == list(sprite.animation_data)


class TestTheAnimationOrderIsTheSpritesAnimationsOrder:
    """One order, not two lists kept in step: ``animation_order`` is ``animation_data``'s order.

    The sprite kept a second list, set only for a loaded file, that an add, an undo or a redo
    did not update (plans/future-work.md, 2026-12-16;
    bugs/2026-12-27-the-animation-order-was-a-second-list.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('opened', ['a new sprite', 'a file opened'])
    @pytest.mark.parametrize(
        'actions',
        [
            pytest.param([_add_animation], id='add'),
            pytest.param([_add_animation, _rename_animation], id='add, rename'),
            pytest.param([_add_animation, _delete_animation], id='add, delete'),
            pytest.param(
                [_add_animation, _add_animation, _delete_animation], id='add twice, delete'
            ),
        ],
    )
    def test_after_each_action_and_every_undo_and_redo(self, actions, opened, tmp_path):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.files_directory = tmp_path
            editor.settle()
            if opened == 'a file opened':
                editor.scene.load_opened_file(
                    write_sprite_of_colored_animations(
                        directory=tmp_path, animation_names=['strip_1', 'strip_2']
                    )
                )
                editor.settle()
            for action in actions:
                action(editor)
                assert _animation_order_is_the_animations_order(editor)
            for key in (pygame.K_z,) * len(actions) + (pygame.K_y,) * len(actions):
                editor.press_with_control(key)
                assert _animation_order_is_the_animations_order(editor)


def _delete_tab_counts(editor: _UndoingEditor) -> dict[str, int]:
    """How many delete-animation tabs each film strip has, by animation."""
    return {
        name: sum(
            1
            for tab in strip.film_strip_widget.film_tabs
            if type(tab).__name__ == 'FilmStripDeleteTab'
        )
        for name, strip in editor.scene.film_strip_sprites.items()
    }


class TestEveryFilmStripHasItsDeleteTab:
    """With several animations every strip has the tab that deletes it, as soon as it is built.

    A strip's tabs were built before its editor was set, so only the strip the editor then
    selected got the delete tab, until another strip was clicked
    (bugs/2026-12-27-only-the-first-film-strip-had-its-delete-tab-after-a-load.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('opened', ['--file', 'a file opened'])
    def test_each_strip_has_one(self, opened, tmp_path):
        names = ['strip_1', 'strip_2', 'strip_3']
        file = write_sprite_of_colored_animations(directory=tmp_path, animation_names=names)
        arguments = ['--file', str(file)] if opened == '--file' else []
        with running_editor_with_posted_input(_UndoingEditor, extra_arguments=arguments) as editor:
            editor.files_directory = tmp_path
            editor.settle()
            if opened == 'a file opened':
                editor.scene.load_opened_file(file)
                editor.settle()

            counts = _delete_tab_counts(editor)

            assert len(counts) > 1
            assert set(counts.values()) == {1}, counts

    @pytest.mark.draws_frames
    def test_the_only_animation_has_none(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()

            assert _delete_tab_counts(editor) == {'strip_1': 0}


def _turn_onion_skinning_on_over_the_selected_animation(editor: _UndoingEditor) -> None:
    editor.press_and_settle(pygame.K_o)


def _marked(editor: _UndoingEditor, animation: str) -> bool:
    return get_onion_skinning_manager().is_frame_onion_skinned(animation, 0)


class TestDeletingAnimationsAndTheirOnionSkinningMarks:
    """The marks belong to the animation: its delete takes them, and its undo gives them back.

    The marks are kept by animation name, so a delete that left them made a new or renamed
    animation of that name show them
    (bugs/2026-12-27-a-deleted-animations-onion-marks-went-to-the-next-of-its-name.md).
    """

    @staticmethod
    def _with_a_marked_second_animation(editor: _UndoingEditor) -> None:
        """Add an animation (selected) and turn onion skinning on: its frame is marked."""
        _add_animation(editor)
        _turn_onion_skinning_on_over_the_selected_animation(editor)
        assert _marked(editor, 'strip_2')

    @pytest.mark.draws_frames
    def test_the_next_animation_of_that_name_is_not_marked(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            self._with_a_marked_second_animation(editor)

            _delete_animation(editor)
            _add_animation(editor)

            assert list(editor.scene.canvas.animated_sprite.animation_data) == [
                'strip_1',
                'strip_2',
            ]
            assert not _marked(editor, 'strip_2')

    @pytest.mark.draws_frames
    def test_an_animation_renamed_to_that_name_is_not_marked(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            self._with_a_marked_second_animation(editor)

            _delete_animation(editor)
            editor.scene.film_strip_coordinator.on_animation_rename('strip_1', 'strip_2')
            editor.settle()

            assert not _marked(editor, 'strip_2')

    @pytest.mark.draws_frames
    def test_undo_gives_the_marks_back_and_redo_takes_them_again(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            self._with_a_marked_second_animation(editor)
            _delete_animation(editor)

            editor.press_with_control(pygame.K_z)
            assert _marked(editor, 'strip_2')

            editor.press_with_control(pygame.K_y)
            assert 'strip_2' not in editor.scene.canvas.animated_sprite.animation_data
            assert not get_onion_skinning_manager().get_animation_onion_state('strip_2')

            editor.press_with_control(pygame.K_z)
            assert _marked(editor, 'strip_2')

    @pytest.mark.draws_frames
    def test_an_added_animation_undone_takes_its_marks_and_redo_gives_them_back(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            self._with_a_marked_second_animation(editor)

            editor.press_with_control(pygame.K_z)
            assert 'strip_2' not in editor.scene.canvas.animated_sprite.animation_data
            assert not get_onion_skinning_manager().get_animation_onion_state('strip_2')

            editor.press_with_control(pygame.K_y)
            assert _marked(editor, 'strip_2')

    @pytest.mark.draws_frames
    def test_an_added_animation_undone_leaves_no_marks_for_the_next_of_its_name(self):
        with running_editor_with_posted_input(_UndoingEditor) as editor:
            editor.settle()
            self._with_a_marked_second_animation(editor)

            editor.press_with_control(pygame.K_z)
            _add_animation(editor)

            assert not _marked(editor, 'strip_2')
