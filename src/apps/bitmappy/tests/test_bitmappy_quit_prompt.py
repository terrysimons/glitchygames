"""Bitmappy asks before quitting with unsaved changes (the owner's design, 2026-12-07).

Every quit reaches the editor through the engine's hook (``Scene.agrees_to_quit``): Esc's or Q's
release, the window's close button and Cmd+Q (SDL sends both as QUIT), and a controller's Back.
With nothing to lose the editor quits at once; with unsaved changes it shows the quit prompt
(``ConfirmationDialogScene``): Save... (focused, quits once the save worked), Quit without saving,
Cancel. "Unsaved" compares what Save would write with what was last saved, loaded or made new, so
undoing back to the saved picture counts as saved.

The real editor runs in the engine's frame harness; what the prompt shows is read from the screen.
"""

from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_with_devices,
    running_editor_with_posted_input,
)
from src.apps.bitmappy.tests.training_library_support import use_training_library

from bitmappy.editor import BitmapEditorScene
from glitchygames.checks import required
from glitchygames.input.input_devices import InputMode
from glitchygames.sprites.animated import SpriteFrame
from glitchygames.ui.dialogs import (
    CONFIRMATION_BUTTON_COLOR,
    CONFIRMATION_FOCUSED_BUTTON_COLOR,
    CONFIRMATION_PANEL_COLOR,
    ConfirmationDialogScene,
    DeleteFrameDialogScene,
    InputConfirmationDialogScene,
    LoadDialogScene,
    SaveDialogScene,
)
from glitchygames.ui.input_settings import holds_input_focus
from glitchygames.user_files import install_user_files
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import pad_button

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

# The prompt's choices, left to right
QUIT_PROMPT_LABELS = ('Save...', 'Quit without saving', 'Cancel')
# The ways a quit reaches the editor from the keyboard and the window
QUIT_ROUTES = ('escape', 'q', 'window close')
# A color the new canvas does not hold
PAINT_COLOR = (200, 30, 40)
# The canvas's log record of a save that could not be written
SAVE_LOGGER = 'game.tools.bitmappy'
SAVE_FAILED_MESSAGE = 'Error saving file'
# Frames enough for a QUIT posted on one frame to be handled and a scene switch to show
SETTLE_FRAMES = 3


def _request_quit(editor: RunningEditor, route: str) -> None:
    """Ask the running editor to quit one way, then let the request be handled and drawn."""
    if route == 'window close':
        editor.run_frame(pygame.event.Event(pygame.QUIT))
    else:
        key = {'escape': pygame.K_ESCAPE, 'q': pygame.K_q}[route]
        editor.key_down(key)
        editor.key_up(key)
    editor.settle(SETTLE_FRAMES)


def _quit_prompt(editor: RunningEditor) -> ConfirmationDialogScene | None:
    """The quit prompt, when it is the active scene.

    Returns:
        ConfirmationDialogScene | None: The prompt, or None when another scene is active.

    """
    scene = editor.manager.active_scene
    return scene if isinstance(scene, ConfirmationDialogScene) else None


def _screen_rgb(position: tuple[float, float]) -> tuple[int, int, int]:
    """The color of a pixel of the display.

    Returns:
        tuple[int, int, int]: The (red, green, blue) color.

    """
    screen = required(pygame.display.get_surface(), what='the display')
    x, y = position
    red, green, blue, *_ = screen.get_at((int(x), int(y)))
    return (red, green, blue)


def _paint(editor: RunningEditor, *, x: int, y: int) -> None:
    """Paint one canvas pixel in PAINT_COLOR with a mouse click, then settle."""
    red, green, blue = PAINT_COLOR
    editor.scene.apply_color(red=red, green=green, blue=blue, alpha=255)
    _click(editor, _canvas_point(editor, x=x, y=y))


def _canvas_point(editor: RunningEditor, *, x: int, y: int) -> tuple[int, int]:
    """The screen position of the center of a canvas pixel.

    Returns:
        tuple[int, int]: The position.

    """
    canvas = editor.scene.canvas
    return (
        canvas.rect.x + x * canvas.pixel_width + canvas.pixel_width // 2,
        canvas.rect.y + y * canvas.pixel_height + canvas.pixel_height // 2,
    )


def _click(editor: RunningEditor, position: tuple[int, int]) -> None:
    """Click the left mouse button at a screen position, then settle."""
    editor.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
    editor.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))
    editor.settle()


def _pixel_at(editor: RunningEditor, *, x: int, y: int) -> tuple[int, int, int]:
    """The RGB of a pixel of the frame on the canvas.

    Returns:
        tuple[int, int, int]: The color.

    """
    red, green, blue, *_ = editor.scene.canvas.canvas_interface.get_pixel_at(x, y)
    return (red, green, blue)


def _painted[EditorType: RunningEditor](editor: EditorType) -> EditorType:
    """Paint one canvas pixel, so the editor has unsaved changes.

    Returns:
        The editor.

    """
    editor.settle()
    _paint(editor, x=0, y=0)
    assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
    return editor


def _choose(editor: RunningEditor, *, keys: list[int]) -> None:
    """Press keys in the prompt, one frame each, then let the choice take effect."""
    for key in keys:
        editor.key_down(key)
        editor.key_up(key)
    editor.settle(SETTLE_FRAMES)


class TestWithNothingToLose:
    """A sprite with no unsaved changes quits at once, every way."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', QUIT_ROUTES)
    def test_a_new_canvas_quits_at_once(self, route):
        """Just started: no prompt, the run ends."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()

            _request_quit(editor, route)

            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    def test_undoing_back_to_the_saved_picture_quits_at_once(self):
        """Paint, then undo: the picture is what it was, so there is nothing to save."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            editor.press_with_control(pygame.K_z)
            assert _pixel_at(editor, x=0, y=0) != PAINT_COLOR
            editor.settle()

            _request_quit(editor, 'escape')

            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    def test_a_saved_picture_quits_at_once_and_a_later_change_asks_again(
        self, tmp_path, monkeypatch
    ):
        """Saved through the Save dialog: no prompt; a stroke after the save asks again."""
        monkeypatch.chdir(tmp_path)
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _save_through_the_save_dialog(editor, file_name='face.toml')

            assert (tmp_path / 'face.toml').is_file()
            assert editor.manager.active_scene is editor.scene
            _paint(editor, x=1, y=0)
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', SAVE_LOGGER, SAVE_FAILED_MESSAGE)
    def test_a_save_that_failed_still_asks(self, tmp_path, monkeypatch):
        """A save that could not be written leaves the changes unsaved."""
        monkeypatch.chdir(tmp_path)
        blocking_file = tmp_path / 'not-a-folder'
        blocking_file.write_text('', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _save_through_the_save_dialog(editor, file_name='not-a-folder/face.toml')

            _request_quit(editor, 'escape')

            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False

    @pytest.mark.draws_frames
    def test_a_dropped_picture_is_a_fresh_start(self, tmp_path):
        """Dropping a picture on the canvas (changes discarded) loads it: no quit prompt."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            picture = editor.write_picture(tmp_path / 'green.png', color=(0, 160, 0))
            editor.drop_file_at(picture, position=editor.scene.canvas.rect.center)
            # The drop asks first (test_bitmappy_replace_prompt.py); the changes are discarded
            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])

            _request_quit(editor, 'escape')

            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    def test_a_new_canvas_after_changes_is_a_fresh_start(self):
        """New (a canvas size) replaces the sprite, the changes discarded: no quit prompt."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            editor.scene.on_new_file_event('8x8')
            editor.settle()
            # New asks first (test_bitmappy_replace_prompt.py); the changes are discarded
            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])

            _request_quit(editor, 'escape')

            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True


class _HandingOverUserFiles:
    """A browser's user files (glitchygames/user_files.py) whose downloads work or are refused."""

    def __init__(self, *, refuse: bool) -> None:
        """Hand over every saved file, or refuse each as UserFiles.save_file says: OSError."""
        self.refuse = refuse
        self.handed_over: list[Path] = []

    def open_file(self, *, accepted_extensions, on_opened, on_failed) -> None:
        raise AssertionError((accepted_extensions, on_opened, on_failed))

    def save_file(self, *, path: Path) -> None:
        if self.refuse:
            message = f'the browser could not start the download of {path}'
            raise OSError(message)
        self.handed_over.append(path)


class TestASaveInTheBrowserCountsOnlyOnceThePlayerHasIt:
    """The drawing is saved for the quit prompt only once the download was handed over.

    The canvas used to note it as saved as soon as the file was written to the page's file
    system, before the hand-over; a refused hand-over then left a drawing the player had no copy
    of counted as saved, and quitting asked nothing (review N-1 of
    bugs/2026-12-13-browser-failed-file-open-is-silent.md).
    """

    @pytest.mark.draws_frames
    def test_a_refused_hand_over_leaves_the_changes_unsaved_and_a_quit_asks(
        self, tmp_path, monkeypatch
    ):
        """The file was written but not handed over: still unsaved, and the quit prompt shows."""
        monkeypatch.chdir(tmp_path)
        install_user_files(user_files=_HandingOverUserFiles(refuse=True))
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            assert editor.scene.has_unsaved_changes()

            _save_through_the_save_dialog(editor, file_name='face.toml')

            assert (tmp_path / 'face.toml').is_file()
            assert editor.scene.has_unsaved_changes()
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False

    @pytest.mark.draws_frames
    def test_a_handed_over_save_is_saved_and_quits_at_once(self, tmp_path, monkeypatch):
        """The download was handed over: nothing to lose, the quit asks nothing."""
        monkeypatch.chdir(tmp_path)
        user_files = _HandingOverUserFiles(refuse=False)
        install_user_files(user_files=user_files)
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)

            _save_through_the_save_dialog(editor, file_name='face.toml')

            assert user_files.handed_over == [Path('face.toml')]
            assert not editor.scene.has_unsaved_changes()
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    def test_a_refused_hand_over_from_the_quit_prompt_does_not_quit(self, tmp_path, monkeypatch):
        """Save... from the prompt, the download refused: the run goes on, still unsaved."""
        monkeypatch.chdir(tmp_path)
        install_user_files(user_files=_HandingOverUserFiles(refuse=True))
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')
            _choose(editor, keys=[pygame.K_RETURN])

            _confirm_the_save_dialog(editor, file_name='face.toml')

            assert editor.manager.quit_requested is False
            assert editor.scene.has_unsaved_changes()


def _save_through_the_save_dialog(editor: RunningEditor, *, file_name: str) -> None:
    """Open the Save dialog as the menu does, name the file, and click Save.

    The name is typed as given, so it is relative to the working folder: a test changes into its
    temporary folder first, as a drawn name must hold nothing of the run (bug 2026-12-13).
    """
    editor.scene.on_save_dialog_event(pygame.event.Event(pygame.USEREVENT))
    editor.settle()
    _confirm_the_save_dialog(editor, file_name=file_name)


def _type_the_name(dialog: SaveDialogScene | LoadDialogScene, *, file_name: str) -> None:
    """Type a file name into a dialog's input box; the name must be relative.

    The box draws the end of a long name, so an absolute name (a ``tmp_path``, which holds the
    xdist worker's number) puts a run-specific value on screen and the frame differs from run
    to run (bug 2026-12-13). A test changes into its temporary folder and types a relative name.

    Raises:
        ValueError: When the name is absolute.

    """
    if Path(file_name).is_absolute():
        message = f'{file_name!r} is absolute: change into the folder and type a relative name'
        raise ValueError(message)
    dialog.dialog.input_box.text = file_name


def _confirm_the_save_dialog(editor: RunningEditor, *, file_name: str) -> None:
    """Name the file in the open Save dialog and click its Save button, then settle."""
    save_dialog = editor.manager.active_scene
    assert isinstance(save_dialog, SaveDialogScene)
    _type_the_name(save_dialog, file_name=file_name)
    _click(editor, save_dialog.dialog.confirm_button.rect.center)
    editor.settle(SETTLE_FRAMES)


def _the_save_dialogs_input_box_as_drawn(editor: RunningEditor) -> bytes:
    """The pixels of the open Save dialog's input box, after the frames settle."""
    save_dialog = editor.manager.active_scene
    assert isinstance(save_dialog, SaveDialogScene)
    editor.settle(SETTLE_FRAMES)
    screen = required(pygame.display.get_surface(), what='the display')
    box = save_dialog.dialog.input_box.rect
    return pygame.image.tobytes(screen.subsurface(box).copy(), 'RGB')


def _open_the_save_dialog(editor: RunningEditor) -> SaveDialogScene:
    """Open the Save dialog as the menu does.

    Returns:
        SaveDialogScene: The open dialog.

    """
    editor.scene.on_save_dialog_event(pygame.event.Event(pygame.USEREVENT))
    editor.settle()
    save_dialog = editor.manager.active_scene
    assert isinstance(save_dialog, SaveDialogScene)
    return save_dialog


# Folders as xdist makes them: the same test, two workers
WORKER_FOLDER_NAMES = ('popen-gw12', 'popen-gw13')


def _drawn_boxes_per_worker_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, name_for: Callable[[Path], str]
) -> list[bytes]:
    """Draw the Save dialog's input box once per worker-named folder, typing name_for(folder).

    The text is set on the box directly, so this can also type an absolute name (the defect).

    Returns:
        list[bytes]: The box's pixels, one entry per folder.

    """
    drawn = []
    for worker in WORKER_FOLDER_NAMES:
        folder = tmp_path / worker / 'test_a_save_dialog_run'
        folder.mkdir(parents=True)
        monkeypatch.chdir(folder)
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            save_dialog = _open_the_save_dialog(editor)
            save_dialog.dialog.input_box.text = name_for(folder)
            drawn.append(_the_save_dialogs_input_box_as_drawn(editor))
    return drawn


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestADrawnFrameHoldsNothingOfTheRun:
    """The same scenario draws the same frames on every run (the drawing tests are compared).

    Bug 2026-12-13: a test typed its temporary folder's path into the Save dialog, and that path
    holds the test worker's number, so frames differed from one run to the next.
    """

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='it types an absolute temporary path on purpose, which holds the worker number'
    )
    def test_an_absolute_name_draws_differently_in_folders_of_different_workers(
        self, tmp_path, monkeypatch
    ):
        """The mechanism: folders differing only in the worker part draw different boxes."""
        drawn = _drawn_boxes_per_worker_folder(
            tmp_path, monkeypatch, name_for=lambda folder: str(folder / 'face.toml')
        )

        assert drawn[0] != drawn[1]

    @pytest.mark.draws_frames
    def test_a_relative_name_draws_the_same_box_in_every_worker_folder(self, tmp_path, monkeypatch):
        """The fix: the same name typed in each folder draws identical boxes."""
        drawn = _drawn_boxes_per_worker_folder(
            tmp_path, monkeypatch, name_for=lambda folder: 'face.toml'
        )

        assert drawn[0] == drawn[1]

    def test_the_typing_helper_refuses_an_absolute_name(self, tmp_path, mocker):
        """A test that types a temporary path fails at once, not at the next driver comparison."""
        dialog = mocker.Mock()
        dialog.dialog.input_box.text = 'untouched'

        with pytest.raises(ValueError, match='is absolute'):
            _type_the_name(dialog, file_name=str(tmp_path / 'face.toml'))

        assert dialog.dialog.input_box.text == 'untouched'

    def test_the_typing_helper_types_a_relative_name(self, mocker):
        """A relative name reaches the input box as given."""
        dialog = mocker.Mock()

        _type_the_name(dialog, file_name='sub/face.toml')

        assert dialog.dialog.input_box.text == 'sub/face.toml'


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestThePromptWithUnsavedChanges:
    """Unsaved changes: every quit shows the prompt, and each choice does what it says."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', QUIT_ROUTES)
    def test_each_quit_shows_the_prompt_on_screen_with_save_focused(self, route):
        """The panel is drawn over the editor, Save... filled as focused; the run goes on."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)

            _request_quit(editor, route)

            prompt = required(_quit_prompt(editor), what='the quit prompt')
            assert editor.manager.quit_requested is False
            assert editor.manager.should_run_frames() is True
            assert tuple(choice.label for choice in prompt.choices) == QUIT_PROMPT_LABELS
            panel_rect = prompt.panel.rect
            assert _screen_rgb((panel_rect.left + 3, panel_rect.top + 3)) == (
                CONFIRMATION_PANEL_COLOR
            )
            save_rect, quit_rect, cancel_rect = prompt.panel.button_rects_on_screen()
            assert _screen_rgb((save_rect.x + 3, save_rect.y + 3)) == (
                CONFIRMATION_FOCUSED_BUTTON_COLOR
            )
            assert _screen_rgb((quit_rect.x + 3, quit_rect.y + 3)) == CONFIRMATION_BUTTON_COLOR
            assert _screen_rgb((cancel_rect.x + 3, cancel_rect.y + 3)) == (
                CONFIRMATION_BUTTON_COLOR
            )

    @pytest.mark.draws_frames
    def test_quit_without_saving_ends_the_run(self):
        """Right moves to Quit without saving; Enter chooses it and the run ends."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')

            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])

            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'keys', [[pygame.K_ESCAPE], [pygame.K_LEFT, pygame.K_RETURN]], ids=['escape', 'cancel']
    )
    def test_cancel_goes_back_to_the_drawing_as_it_was(self, keys):
        """Esc (or the Cancel button) returns to the editor with the stroke kept; it asks again."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')

            _choose(editor, keys=keys)

            assert editor.manager.active_scene is editor.scene
            assert editor.manager.quit_requested is False
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
            assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == PAINT_COLOR
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is not None

    @pytest.mark.draws_frames
    def test_save_writes_the_file_then_ends_the_run(self, tmp_path, monkeypatch):
        """Save... opens the Save dialog; once the file is written, the run ends."""
        monkeypatch.chdir(tmp_path)
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')

            _choose(editor, keys=[pygame.K_RETURN])
            _confirm_the_save_dialog(editor, file_name='face.toml')

            assert (tmp_path / 'face.toml').is_file()
            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    def test_cancelling_the_save_dialog_goes_back_to_the_drawing(self):
        """Save..., then Cancel in the Save dialog: back to the editor, nothing lost, not quit."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')
            _choose(editor, keys=[pygame.K_RETURN])
            save_dialog = editor.manager.active_scene
            assert isinstance(save_dialog, SaveDialogScene)

            _click(editor, save_dialog.dialog.cancel_button.rect.center)
            editor.settle(SETTLE_FRAMES)

            assert editor.manager.active_scene is editor.scene
            assert editor.manager.quit_requested is False
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
            assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == PAINT_COLOR
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is not None

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', SAVE_LOGGER, SAVE_FAILED_MESSAGE)
    def test_a_save_that_failed_from_the_prompt_does_not_quit(self, tmp_path, monkeypatch):
        """Save... with a file that cannot be written: the run goes on, the changes kept."""
        monkeypatch.chdir(tmp_path)
        blocking_file = tmp_path / 'not-a-folder'
        blocking_file.write_text('', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')
            _choose(editor, keys=[pygame.K_RETURN])

            _confirm_the_save_dialog(editor, file_name='not-a-folder/face.toml')

            assert editor.manager.quit_requested is False
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
            assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == PAINT_COLOR

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', SAVE_LOGGER, SAVE_FAILED_MESSAGE)
    @pytest.mark.parametrize('opened_from', ['menu', 'quit prompt'])
    def test_a_failed_save_says_why_in_the_debug_box(self, tmp_path, monkeypatch, opened_from):
        """Either Save dialog the editor opens tells the user why nothing was saved."""
        monkeypatch.chdir(tmp_path)
        blocking_file = tmp_path / 'not-a-folder'
        blocking_file.write_text('', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            if opened_from == 'menu':
                _open_the_save_dialog(editor)
            else:
                _request_quit(editor, 'escape')
                _choose(editor, keys=[pygame.K_RETURN])

            _confirm_the_save_dialog(editor, file_name='not-a-folder/face.toml')

            assert editor.manager.active_scene is editor.scene
            # The box wraps its text: compare the words
            message = ' '.join(editor.scene.debug_text.text.split())
            assert message.startswith('Error saving not-a-folder')

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', QUIT_ROUTES)
    def test_another_quit_while_the_prompt_is_open_keeps_it_open(self, route):
        """A second Esc, Q or window close does not quit without saving: the prompt stays."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _request_quit(editor, 'escape')
            prompt = _quit_prompt(editor)

            _request_quit(editor, route)

            assert editor.manager.quit_requested is False
            if route == 'escape':
                # Esc in the prompt is its Cancel: back to the drawing
                assert editor.manager.active_scene is editor.scene
            else:
                assert _quit_prompt(editor) is prompt

    @pytest.mark.draws_frames
    def test_two_quits_in_one_frame_open_one_prompt(self, mocker):
        """Two window closes handled in one frame, before the switch: one prompt, no quit."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            prompts_built = mocker.spy(ConfirmationDialogScene, '__init__')

            editor.run_frame(pygame.event.Event(pygame.QUIT), pygame.event.Event(pygame.QUIT))
            editor.settle(SETTLE_FRAMES)

            prompt = required(_quit_prompt(editor), what='the quit prompt')
            assert prompts_built.call_count == 1
            assert editor.manager.quit_requested is False
            assert prompt.previous_scene is editor.scene

    @pytest.mark.draws_frames
    def test_a_quit_while_the_save_dialog_is_open_keeps_it_open(self):
        """A window close while the Save dialog is open neither quits nor leaves the dialog."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            editor.scene.on_save_dialog_event(pygame.event.Event(pygame.USEREVENT))
            editor.settle()
            save_dialog = editor.manager.active_scene
            assert isinstance(save_dialog, SaveDialogScene)

            _request_quit(editor, 'window close')

            assert editor.manager.quit_requested is False
            assert editor.manager.active_scene is save_dialog


# The color of the sprite opened with --file
FILE_COLOR = (0, 0, 200)
# The canvas's size at start (the picture opened with --file has it)
STARTING_CANVAS_SIZE = 32


def _set_a_sprite_hitbox(sprite) -> None:
    """Give the sprite a default hitbox, a field Save writes that no pixel shows."""
    sprite.default_hitbox = pygame.Rect(0, 0, 1, 1)


def _set_a_frame_hitbox(sprite) -> None:
    """Give the first frame an explicit hitbox."""
    next(iter(sprite._animations.values()))[0].hitbox = pygame.Rect(0, 0, 1, 1)


def _tag_the_sprite(sprite) -> None:
    """Add a tag."""
    sprite.tags = [*sprite.tags, 'edited']


class TestAChangeThatNoPixelShowsStillAsks:
    """Save writes more than pixels, so a change to any of it asks before the editor quits.

    The unsaved check used to digest a hand-picked set (pixels, durations, animation names), so
    an edit to a hitbox or a loop flag was lost with no prompt
    (bugs/2026-12-28-the-unsaved-check-missed-what-a-save-writes.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', QUIT_ROUTES)
    @pytest.mark.parametrize(
        'change',
        [_set_a_sprite_hitbox, _set_a_frame_hitbox, _tag_the_sprite],
        ids=lambda change: change.__name__,
    )
    def test_a_quit_asks(self, route, change):
        """With only that field changed the editor has unsaved changes and the quit prompts."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            assert not editor.scene.has_unsaved_changes()

            change(editor.scene.canvas.animated_sprite)

            assert editor.scene.has_unsaved_changes()
            _request_quit(editor, route)
            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('route', QUIT_ROUTES)
    def test_a_loop_flag_of_an_animation_of_two_frames_asks(self, route):
        """Only the loop flag changes: with two frames, flipping it does not change the layout.

        A one-frame sprite is a still picture, and its loop flag changes which layout is written;
        two frames pin the flag alone.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            sprite = editor.scene.canvas.animated_sprite
            name = next(iter(sprite._animations))
            sprite.add_frame(name, SpriteFrame.sharing(sprite._animations[name][0]))
            editor.scene.remember_content_as_saved()
            assert not editor.scene.has_unsaved_changes()

            sprite._loop_flags[name] = not sprite._loop_flags.get(name, True)

            assert editor.scene.has_unsaved_changes()
            _request_quit(editor, route)
            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False


@contextlib.contextmanager
def _editor_with_a_file_opened(tmp_path: Path) -> Generator[UndoingEditor]:
    """Run the editor on a picture opened with --file, painted once (so unsaved).

    Yields:
        UndoingEditor: The running editor.

    """
    picture_path = tmp_path / 'blue.png'
    picture = pygame.Surface((STARTING_CANVAS_SIZE, STARTING_CANVAS_SIZE))
    picture.fill(FILE_COLOR)
    pygame.image.save(picture, str(picture_path))
    with running_editor_with_posted_input(
        UndoingEditor, extra_arguments=['--file', str(picture_path)]
    ) as editor:
        editor.settle()
        assert _pixel_at(editor, x=1, y=1) == FILE_COLOR
        yield _painted(editor)


def _the_drawing_is_kept_and_a_quit_still_asks(editor: RunningEditor) -> None:
    """Back in the editor: the stroke on screen and in the sprite, and a quit still asks."""
    assert editor.manager.active_scene is editor.scene
    assert editor.manager.quit_requested is False
    assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == PAINT_COLOR
    assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
    _request_quit(editor, 'escape')
    assert _quit_prompt(editor) is not None
    assert editor.manager.quit_requested is False


def _cancel_the_input_dialog(editor: RunningEditor) -> None:
    """Click the Cancel button of the open Save, Load or New dialog, then settle."""
    dialog = editor.manager.active_scene
    assert isinstance(dialog, InputConfirmationDialogScene)
    _click(editor, dialog.dialog.cancel_button.rect.center)
    editor.settle(SETTLE_FRAMES)


class TestWithAFileOpenedFromTheCommandLine:
    """--file: leaving a dialog never opens the file again over the drawing (bugs/2026-12-07)."""

    @pytest.mark.draws_frames
    def test_save_then_cancel_from_the_prompt_keeps_the_drawing(self, tmp_path):
        """Esc, Save..., Cancel: the stroke is still there, and the next Esc still asks."""
        with _editor_with_a_file_opened(tmp_path) as editor:
            _request_quit(editor, 'escape')
            _choose(editor, keys=[pygame.K_RETURN])

            _cancel_the_input_dialog(editor)

            _the_drawing_is_kept_and_a_quit_still_asks(editor)

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', SAVE_LOGGER, SAVE_FAILED_MESSAGE)
    def test_a_failed_save_from_the_prompt_keeps_the_drawing(self, tmp_path, monkeypatch):
        """Esc, Save... to a file that cannot be written: the stroke stays, a quit still asks."""
        monkeypatch.chdir(tmp_path)
        blocking_file = tmp_path / 'not-a-folder'
        blocking_file.write_text('', encoding='utf-8')
        with _editor_with_a_file_opened(tmp_path) as editor:
            _request_quit(editor, 'escape')
            _choose(editor, keys=[pygame.K_RETURN])

            _confirm_the_save_dialog(editor, file_name='not-a-folder/face.toml')

            _the_drawing_is_kept_and_a_quit_still_asks(editor)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('dialog', ['save', 'load', 'new'])
    def test_a_file_dialog_cancelled_from_the_menu_keeps_the_drawing(self, tmp_path, dialog):
        """The menu's Save, Load or New dialog, cancelled: the stroke stays, a quit still asks."""
        with _editor_with_a_file_opened(tmp_path) as editor:
            open_dialog = {
                'save': editor.scene.on_save_dialog_event,
                'load': editor.scene.on_load_dialog_event,
                'new': editor.scene.on_new_canvas_dialog_event,
            }[dialog]
            open_dialog(pygame.event.Event(pygame.USEREVENT))
            editor.settle()

            _cancel_the_input_dialog(editor)

            _the_drawing_is_kept_and_a_quit_still_asks(editor)

    @pytest.mark.draws_frames
    def test_the_delete_frame_dialog_cancelled_keeps_the_drawing(self, tmp_path):
        """The film strip's delete-frame dialog, cancelled: the stroke stays, a quit still asks.

        The delete-animation dialog needs a second animation; the engine's dialog checks
        (tests/ui/test_dialogs.py) cover it with every other dialog kind.
        """
        with _editor_with_a_file_opened(tmp_path) as editor:
            editor.scene.film_strip_coordinator.show_delete_frame_confirmation(
                editor.scene.canvas.current_animation, 0
            )
            editor.settle()
            delete_dialog = editor.manager.active_scene
            assert isinstance(delete_dialog, DeleteFrameDialogScene)

            _click(editor, delete_dialog.dialog.cancel_button.rect.center)
            editor.settle(SETTLE_FRAMES)

            _the_drawing_is_kept_and_a_quit_still_asks(editor)


class TestAQuickEscapeInAFileDialog:
    """Esc pressed and let go in one frame is the dialog's alone, never also a quit."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('has_unsaved_changes', [False, True], ids=['saved', 'unsaved'])
    @pytest.mark.parametrize('dialog', ['save', 'load', 'new'])
    def test_escape_pressed_and_let_go_in_one_frame_only_closes_a_file_dialog(
        self, dialog, has_unsaved_changes
    ):
        """One quick Esc closes the dialog: the editor neither closes nor asks about quitting.

        bugs/2026-12-15-escape-pressed-and-let-go-in-one-frame-closes-the-dialog-and-the-game.md
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            if has_unsaved_changes:
                _painted(editor)
            open_dialog = {
                'save': editor.scene.on_save_dialog_event,
                'load': editor.scene.on_load_dialog_event,
                'new': editor.scene.on_new_canvas_dialog_event,
            }[dialog]
            open_dialog(pygame.event.Event(pygame.USEREVENT))
            editor.settle()
            assert isinstance(editor.manager.active_scene, InputConfirmationDialogScene)

            editor.press_key(pygame.K_ESCAPE)
            editor.settle(SETTLE_FRAMES)

            assert editor.manager.active_scene is editor.scene
            assert editor.manager.quit_requested is False


# A small sprite as the AI answers one, and as a file the Load dialog opens
SMALL_SPRITE_TOML = (
    '[sprite]\nname = "ball"\npixels = """\n#.\n.#\n"""\n\n'
    '[colors."#"]\nred = 255\ngreen = 0\nblue = 0\n\n'
    '[colors."."]\nred = 0\ngreen = 0\nblue = 255\n'
)
# The color of the sprite's "#" pixels
SMALL_SPRITE_COLOR = (255, 0, 0)


class TestWhereALoadedSpriteCameFrom:
    """A load counts as saved only when it is a file the user opened, not an AI answer."""

    @pytest.mark.draws_frames
    def test_an_ai_sprite_asks_before_quitting(self, mocker, tmp_path):
        """The AI's sprite exists only in a temp file that is deleted: a quit asks first."""
        use_training_library(mocker, examples=[])
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            # The AI's temp file lands here (the harness's own temp folders are made before)
            mocker.patch.object(tempfile, 'tempdir', str(tmp_path))

            with editor.scene.replacing_content():
                editor.scene._ai_integration._load_ai_sprite('request-1', SMALL_SPRITE_TOML)
            editor.settle()

            assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == SMALL_SPRITE_COLOR
            # The answer's temp file is deleted once loaded: the sprite is nowhere on disk
            assert list(tmp_path.glob('*.toml')) == []
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False

    @pytest.mark.draws_frames
    def test_a_sprite_opened_with_the_load_dialog_quits_at_once(self, tmp_path, monkeypatch):
        """Paint, then Load a file from the menu: the file is what is open, nothing to save."""
        monkeypatch.chdir(tmp_path)
        sprite_path = tmp_path / 'ball.toml'
        sprite_path.write_text(SMALL_SPRITE_TOML, encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            editor.scene.on_load_dialog_event(pygame.event.Event(pygame.USEREVENT))
            editor.settle()
            load_dialog = editor.manager.active_scene
            assert isinstance(load_dialog, LoadDialogScene)
            _type_the_name(load_dialog, file_name='ball.toml')

            _click(editor, load_dialog.dialog.confirm_button.rect.center)
            editor.settle(SETTLE_FRAMES)
            # Load asks first (test_bitmappy_replace_prompt.py); the changes are discarded
            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])

            assert editor.manager.active_scene is editor.scene
            assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == SMALL_SPRITE_COLOR
            _request_quit(editor, 'escape')
            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True


class TestAControllerQuits:
    """A controller's Back asks to quit; the D-pad, A and B answer the prompt."""

    @pytest.mark.draws_frames
    def test_back_quits_at_once_with_nothing_to_lose(self):
        """Back with no unsaved changes ends the run."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            editor.settle()

            _press_pad(editor, pygame.CONTROLLER_BUTTON_BACK)

            assert _quit_prompt(editor) is None
            assert editor.manager.quit_requested is True

    @pytest.mark.draws_frames
    def test_back_with_changes_shows_the_prompt_and_b_cancels(self):
        """Back shows the prompt; B cancels it, back to the drawing."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            _painted(editor)

            _press_pad(editor, pygame.CONTROLLER_BUTTON_BACK)
            assert _quit_prompt(editor) is not None
            assert editor.manager.quit_requested is False

            _press_pad(editor, pygame.CONTROLLER_BUTTON_B)
            assert editor.manager.active_scene is editor.scene
            assert editor.manager.quit_requested is False
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
            assert _screen_rgb(_canvas_point(editor, x=0, y=0)) == PAINT_COLOR

    @pytest.mark.draws_frames
    def test_the_d_pad_and_a_choose_quit_without_saving(self):
        """D-pad Right moves to Quit without saving; A chooses it and the run ends."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            _painted(editor)
            _press_pad(editor, pygame.CONTROLLER_BUTTON_BACK)

            _press_pad(editor, pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
            _press_pad(editor, pygame.CONTROLLER_BUTTON_A)

            assert editor.manager.quit_requested is True


def _press_pad(editor, button: int) -> None:
    """Press and release a button of the stand-in pad, then settle."""
    for pressed in (True, False):
        editor.run_frame(
            pad_button(input_mode=InputMode.AUTO, pad=STAND_IN_PAD, button=button, pressed=pressed)
        )
    editor.settle(SETTLE_FRAMES)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheMouseCursorIsTheGamesAfterTheCanvasHidesIt:
    """The canvas hides the cursor while the mouse is over it: a dialog opening must show it again.

    pygame.mouse.get_visible() is SDL's, one per process. The sweep of
    bugs/2026-12-13-input-box-leaves-key-repeat-on.md found the canvas hid it on entering and
    showed it only on a motion event outside the canvas, which a dialog over it never gets.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('dialog', ['save', 'load', 'new'])
    def test_a_dialog_opened_over_the_canvas_shows_the_cursor(self, tmp_path, dialog):
        with _editor_with_a_file_opened(tmp_path) as editor:
            canvas_center = editor.scene.canvas.rect.center
            editor.run_frame(
                pygame.event.Event(
                    pygame.MOUSEMOTION, pos=canvas_center, rel=(1, 1), buttons=(0, 0, 0)
                )
            )
            assert pygame.mouse.get_visible() is False
            open_dialog = {
                'save': editor.scene.on_save_dialog_event,
                'load': editor.scene.on_load_dialog_event,
                'new': editor.scene.on_new_canvas_dialog_event,
            }[dialog]

            open_dialog(pygame.event.Event(pygame.USEREVENT))
            editor.settle()

            assert pygame.mouse.get_visible() is True

    @pytest.mark.draws_frames
    def test_the_cursor_the_game_had_hidden_stays_hidden_after_the_canvas_is_left(self, tmp_path):
        with _editor_with_a_file_opened(tmp_path) as editor:
            pygame.mouse.set_visible(False)
            try:
                canvas = editor.scene.canvas
                editor.run_frame(
                    pygame.event.Event(
                        pygame.MOUSEMOTION, pos=canvas.rect.center, rel=(1, 1), buttons=(0, 0, 0)
                    )
                )
                editor.run_frame(
                    pygame.event.Event(
                        pygame.MOUSEMOTION, pos=(0, 0), rel=(-1, -1), buttons=(0, 0, 0)
                    )
                )

                assert pygame.mouse.get_visible() is False
            finally:
                # The game's own hidden cursor survived; showing it again is the test's job
                pygame.mouse.set_visible(True)

    @pytest.mark.draws_frames
    def test_ending_the_hover_over_the_canvas_shows_the_cursor(self, tmp_path):
        with _editor_with_a_file_opened(tmp_path) as editor:
            editor.run_frame(
                pygame.event.Event(
                    pygame.MOUSEMOTION,
                    pos=editor.scene.canvas.rect.center,
                    rel=(1, 1),
                    buttons=(0, 0, 0),
                )
            )
            assert pygame.mouse.get_visible() is False

            editor.scene.canvas.end_hover()

            assert pygame.mouse.get_visible() is True

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('widgets_let_go_of_the_focus')
    def test_a_motion_over_the_canvas_in_the_frame_the_dialog_opens_does_not_hide_it_again(
        self, tmp_path
    ):
        with _editor_with_a_file_opened(tmp_path) as editor:
            canvas_center = editor.scene.canvas.rect.center
            motion = pygame.event.Event(
                pygame.MOUSEMOTION, pos=canvas_center, rel=(1, 1), buttons=(0, 0, 0)
            )
            editor.run_frame(motion)
            assert pygame.mouse.get_visible() is False

            # The dialog is asked for, then a motion over the canvas reaches the editor in the
            # same frame, before the dialog takes over at its end
            editor.scene.on_save_dialog_event(pygame.event.Event(pygame.USEREVENT))
            editor.run_frame(motion)
            editor.settle()

            assert pygame.mouse.get_visible() is True

    @pytest.mark.draws_frames
    def test_the_cursor_is_hidden_again_over_the_canvas_once_the_dialog_is_gone(self, tmp_path):
        with _editor_with_a_file_opened(tmp_path) as editor:
            motion = pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=editor.scene.canvas.rect.center,
                rel=(1, 1),
                buttons=(0, 0, 0),
            )
            editor.run_frame(motion)
            editor.scene.on_save_dialog_event(pygame.event.Event(pygame.USEREVENT))
            editor.settle()
            assert pygame.mouse.get_visible() is True
            _cancel_the_input_dialog(editor)

            editor.run_frame(motion)

            assert pygame.mouse.get_visible() is False

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('widgets_let_go_of_the_focus')
    def test_the_editors_cleanup_lets_go_of_the_debug_boxs_focus(self, tmp_path):
        """A focused debug text box holds SDL's key repeat; the editor's cleanup releases it."""
        with _editor_with_a_file_opened(tmp_path) as editor:
            debug_text = editor.scene.debug_text
            debug_text.activate()
            assert holds_input_focus(holder=debug_text) is True

            editor.scene.cleanup()

            assert debug_text.is_active is False
            assert holds_input_focus(holder=debug_text) is False

    @pytest.mark.draws_frames
    def test_the_editors_cleanup_ends_the_hover_and_shows_the_cursor(self, tmp_path):
        with _editor_with_a_file_opened(tmp_path) as editor:
            editor.run_frame(
                pygame.event.Event(
                    pygame.MOUSEMOTION,
                    pos=editor.scene.canvas.rect.center,
                    rel=(1, 1),
                    buttons=(0, 0, 0),
                )
            )
            assert pygame.mouse.get_visible() is False

            editor.scene.cleanup()

            assert pygame.mouse.get_visible() is True


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once():
    """One Esc, pressed then let go, asks to quit once: on its release, as every scene does.

    The quit prompt's tests here read what that QUIT then does.

    Each half counts (``RunningGame.quits_asked_for_by``), so a press that quit as well would
    show (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with running_editor_with_posted_input(UndoingEditor) as editor:
        if not isinstance(editor.manager.active_scene, BitmapEditorScene):
            pytest.fail(f'The editor is not up: {editor.manager.active_scene}')

        assert editor.quits_asked_for_by(pygame.K_ESCAPE) == (0, 1)
