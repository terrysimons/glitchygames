"""Test suite for UI Dialog components.

This module consolidates tests from:
- test_ui_dialogs.py: Dialog scene functionality
- test_dialogs_coverage.py: Coverage tests for dialogs module
- test_dialogs_deeper_coverage.py: Deeper coverage tests for dialogs module
- test_input_dialog_coverage.py: InputDialog coverage tests

Every dialog here is real: real scenes on the real display, real sprite groups, real fonts
(through FontManager) and real pygame events. Drawing is checked by reading the pixels drawn.
The previous scene is a real Scene; only its canvas (the Bitmappy editor's, which these
dialogs hand file names to) is a small recording stand-in.
"""

import contextlib
import gc
import inspect
import itertools
import logging
import random
import shutil
import sys
import weakref
from pathlib import Path, PureWindowsPath

import numpy as np
import pygame
import pytest
from pydantic import ValidationError

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.checks import required
from glitchygames.events import (
    HashableEvent,
    KeyEvent,
    MouseButtonEvent,
)
from glitchygames.fonts.font_manager import FontManager
from glitchygames.input.input_devices import InputMode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.opacity import shown_rgb_bytes
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.scenes import Scene
from glitchygames.ui import InputDialog, dialogs
from glitchygames.ui.dialogs import (
    CONFIRMATION_BORDER_COLOR,
    CONFIRMATION_BUTTON_COLOR,
    CONFIRMATION_FOCUSED_BUTTON_COLOR,
    CONFIRMATION_PANEL_COLOR,
    KEEP_CHOICE_LABEL,
    REFUSED_FILE_NAME_PROMPT,
    REPLACE_CHOICE_LABEL,
    ConfirmationChoice,
    ConfirmationDialogScene,
    DeleteAnimationDialogScene,
    DeleteFrameDialogScene,
    InputConfirmationDialogScene,
    LoadDialogScene,
    NewCanvasDialogScene,
    SaveDialogScene,
    _file_name_problem,
    _get_load_path,
    _get_save_path,
)
from glitchygames.ui.input_settings import held_input_focus_names
from glitchygames.user_files import install_user_files, installed_user_files
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import key_event, pad_button, pad_button_handlers
from tests.ui.key_repeat_support import (
    BUSY_GAME,
    QUIET_GAME,
    watch_game_input,
)
from tests.ui.running_widgets_support import WidgetStage, running_widgets

# Test constants from test_input_dialog_coverage.py
TEST_INPUT_DIALOG_X = 100
TEST_INPUT_DIALOG_Y = 100
TEST_INPUT_DIALOG_WIDTH = 400
TEST_INPUT_DIALOG_HEIGHT = 200

# InputDialog.update's colours
INPUT_DIALOG_BACKGROUND_COLOR = (0, 0, 0)
INPUT_DIALOG_BORDER_COLOR = (128, 128, 128)

# A colour no widget draws, filled in first so a test can tell what was drawn over it
MARKER_COLOR = (1, 2, 3)

# Text pixels: every channel above this (white text, antialiased edges excluded)
TEXT_CHANNEL_THRESHOLD = 200


class _RecordingCanvas:
    """Stands in for the Bitmappy canvas: records the paths the dialogs hand it."""

    def __init__(self):
        self.loaded_paths = []
        self.saved_paths = []
        self.save_error = None

    def on_load_file_event(self, path):
        self.loaded_paths.append(path)

    def on_save_file_event(self, path):
        if self.save_error is not None:
            raise self.save_error
        self.saved_paths.append(path)


class _RecordingDebugText:
    """Stands in for the editor's debug text box: holds the message shown."""

    def __init__(self):
        self.text = ''


class _RecordingUserFiles:
    """Stands in for a browser's user files: records the files handed to the player."""

    def __init__(self):
        self.saved_files = []

    def open_file(self, *, accepted_extensions, on_opened, on_failed):
        raise AssertionError((accepted_extensions, on_opened, on_failed))

    def save_file(self, *, path):
        self.saved_files.append(path)


class _RefusingUserFiles(_RecordingUserFiles):
    """A browser's user files whose hand-over fails, as UserFiles.save_file says: OSError."""

    def save_file(self, *, path):
        message = f'the browser could not start the download of {path}'
        raise OSError(message)


class _PreviousScene(Scene):
    """A real scene for the dialogs to return to, with a recording canvas."""

    NAME = 'PreviousScene'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.canvas = _RecordingCanvas()
        self.new_file_dimensions = []

    def on_new_file_event(self, dimensions):
        self.new_file_dimensions.append(dimensions)


@pytest.fixture
def previous_scene():
    """A real previous scene with one sprite in its group.

    Returns:
        _PreviousScene: The scene.
    """
    scene = _PreviousScene(groups=pygame.sprite.LayeredDirty())
    sprite = pygame.sprite.DirtySprite(scene.all_sprites)
    image = pygame.Surface((4, 4))
    sprite.image, sprite.rect = image, image.get_rect()
    sprite.dirty = 0
    return scene


def _new_canvas_dialog(scene, **keyword_arguments):
    """The New Canvas dialog over a scene, handing it the size as Bitmappy's editor has it.

    Returns:
        NewCanvasDialogScene: The dialog.

    """
    return NewCanvasDialogScene(
        previous_scene=scene, on_new_canvas=scene.on_new_file_event, **keyword_arguments
    )


def _load_dialog(scene, **keyword_arguments):
    """The Load dialog over a scene, handing its canvas the file's path.

    Returns:
        LoadDialogScene: The dialog.

    """
    return LoadDialogScene(
        previous_scene=scene, on_load=scene.canvas.on_load_file_event, **keyword_arguments
    )


def _save_dialog(scene, **keyword_arguments):
    """The Save dialog over a scene, handing its canvas the file's path.

    Returns:
        SaveDialogScene: The dialog.

    """
    return SaveDialogScene(
        previous_scene=scene, on_save=scene.canvas.on_save_file_event, **keyword_arguments
    )


def _show_in_debug_text(scene):
    """Return an ``on_error`` showing the message in the scene's debug text, as the editor does."""

    def show(message):
        scene.debug_text.text = message

    return show


def _key_down(key, unicode='', mod=0):
    """Build a real key down event.

    Returns:
        HashableEvent: The event.
    """
    return KeyEvent(pygame.KEYDOWN, key=key, unicode=unicode, mod=mod)


def _key_up(key, mod=0):
    """Build a real key up event.

    Returns:
        HashableEvent: The event.
    """
    return KeyEvent(pygame.KEYUP, key=key, mod=mod)


def _mouse_up(position):
    """Build a real left mouse button up event.

    Returns:
        HashableEvent: The event.
    """
    return MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=position, button=1)


def _install_mouse_position(position):
    """Make this frame's polled mouse position (current_input()) the given one."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=position,
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        ),
    )


class _StageBelowTheDialog(WidgetStage):
    """The running stage a dialog is shown over, with a canvas recording what the dialogs hand it.

    It stands for the Bitmappy editor, as ``_PreviousScene`` does for a dialog never shown.
    """

    NAME = 'StageBelowTheDialog'

    def setup(self):
        """Lay the stage; start with nothing handed to the canvas."""
        super().setup()
        self.canvas = _RecordingCanvas()
        self.new_file_dimensions = []

    def on_new_file_event(self, dimensions):
        self.new_file_dimensions.append(dimensions)


@contextlib.contextmanager
def _dialog_on_the_stage(make_dialog, **stage_options):
    """Run the stage, then show the dialog ``make_dialog`` builds over it, as a game opens one.

    The dialog is the active scene, set up by the scene manager (its box has the focus), so the
    input the stage posts goes to it through the engine's frame
    (tests/ui/running_widgets_support.py).

    Args:
        make_dialog: Builds the dialog scene over the scene it is given.
        stage_options: ``running_widgets``' options (stand-in devices and their input mode).

    Yields:
        tuple: The running stage and the dialog scene.
    """
    with running_widgets(scene_class=_StageBelowTheDialog, **stage_options) as stage:
        dialog = make_dialog(stage.scene)
        stage.open_scene(dialog)
        yield stage, dialog


def _input_confirmation_dialog(previous_scene):
    """The plain input dialog over a scene.

    Returns:
        InputConfirmationDialogScene: The dialog.
    """
    return InputConfirmationDialogScene(previous_scene=previous_scene)


def _rgb_at(surface, position):
    """Return the RGB colour of one pixel (the alpha is not the point here).

    Returns:
        tuple: The (red, green, blue) colour.
    """
    return tuple(surface.get_at(position))[:3]


def _text_pixel_count(surface, area):
    """Count the near-white (text) pixels inside an area of a surface, as the window shows them.

    A pixel with alpha 0 on a display with per-pixel alpha (macOS's) shows black whatever its
    red, green and blue (``opacity.shown_rgb_bytes``), so text that is white but transparent is
    not counted: on the dummy driver this reads the colors.

    Returns:
        int: The number of text pixels.
    """
    region = surface.subsurface(area)
    shown_pixels = np.frombuffer(shown_rgb_bytes(surface=region), dtype=np.uint8).reshape(
        region.get_height(), region.get_width(), 3
    )
    return int((shown_pixels > TEXT_CHANNEL_THRESHOLD).all(axis=2).sum())


# ============================================================================
# From test_ui_dialogs.py
# ============================================================================


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputConfirmationDialogScene:
    """Test InputConfirmationDialogScene functionality."""

    def test_input_confirmation_dialog_scene_init(self, previous_scene):
        """The scene builds a real InputDialog, half the screen's size, centred on it."""
        scene = InputConfirmationDialogScene(previous_scene=previous_scene)

        screen_rect = required(pygame.display.get_surface(), what='the display').get_rect()
        assert isinstance(scene.dialog, InputDialog)
        assert scene.dialog.rect.size == (screen_rect.width // 2, screen_rect.height // 2)
        assert scene.dialog.rect.center == screen_rect.center
        assert scene.dialog.dialog_text_sprite.text_box.text == scene.DIALOG_TEXT
        assert scene.dialog.dialog_text_sprite.border_width == 0
        assert scene.dialog.cancel_button.name == scene.CANCEL_TEXT
        assert scene.dialog.confirm_button.name == scene.CONFIRMATION_TEXT
        assert scene.dialog.input_box in scene.all_sprites

    @pytest.mark.draws_frames
    def test_input_confirmation_dialog_cancellation(self):
        """Releasing Escape in the active input box deactivates it; the dialog stays open.

        The release is a lone one (Escape's press would cancel the dialog): a key held as the
        dialog came up and let go in it, which the engine hands the active scene.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            assert scene.dialog.input_box.is_active is True

            stage.key_up(pygame.K_ESCAPE)

            assert scene.dialog.input_box.is_active is False
            assert scene.next_scene is None
            assert stage.manager.active_scene is scene

    @pytest.mark.draws_frames
    def test_escape_key_down_cancels_the_dialog_and_types_nothing(self):
        """Pressing Escape in the input box cancels the dialog without typing (BUGS.md #165.6)."""
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            # pygame delivers Escape's key-down with unicode '\x1b'
            stage.type_key(pygame.K_ESCAPE, unicode='\x1b')

            assert not scene.dialog.input_box.text
            # The dialog went back to the scene below it, at the frame's end
            assert stage.manager.active_scene is stage.scene

    @pytest.mark.draws_frames
    def test_control_character_key_down_types_nothing(self, mocker):
        """A key-down whose unicode is a control character (Ctrl+A) adds nothing to the input."""
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            typed = mocker.spy(scene.dialog.input_box, 'on_key_down_event')

            stage.type_key(pygame.K_a, unicode='\x01')

            assert typed.call_count == 1
            assert not scene.dialog.input_box.text
            assert scene.next_scene is None

    @pytest.mark.draws_frames
    def test_dialog_scene_draws_its_dialog_on_the_display(self, previous_scene):
        """Drawing the scene's sprites puts the dialog's border at its rect on the display."""
        scene = InputConfirmationDialogScene(previous_scene=previous_scene)
        scene.setup()
        screen = required(pygame.display.get_surface(), what='the display')
        # LayeredDirty's first draw paints its background over the whole screen
        background = pygame.Surface(screen.get_size())
        background.fill(MARKER_COLOR)

        scene.all_sprites.update()
        scene.all_sprites.draw(screen, bgd=background)

        dialog_rect = scene.dialog.rect
        assert _rgb_at(screen, dialog_rect.topleft) == INPUT_DIALOG_BORDER_COLOR
        assert _rgb_at(screen, (dialog_rect.left + 2, dialog_rect.top + 2)) == (
            INPUT_DIALOG_BACKGROUND_COLOR
        )
        # Nothing is drawn outside the dialog
        assert _rgb_at(screen, (dialog_rect.left - 1, dialog_rect.top)) == MARKER_COLOR
        assert _rgb_at(screen, (dialog_rect.right, dialog_rect.bottom)) == MARKER_COLOR


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDialogScenesUseTheirGroups:
    """The New, Load and Save dialog scenes keep the sprite group they are given (BUGS.md #135)."""

    @pytest.mark.parametrize(
        'scene_class', [NewCanvasDialogScene, LoadDialogScene, SaveDialogScene]
    )
    def test_dialog_scene_uses_the_given_group(self, previous_scene, scene_class):
        """The scene's sprites go in the group passed in, not in a new one."""
        groups = pygame.sprite.LayeredDirty()

        scene = scene_class(previous_scene=previous_scene, groups=groups)

        assert scene.all_sprites is groups
        assert scene.dialog in groups


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestLoadDialogScene:
    """Test LoadDialogScene functionality."""

    def test_load_dialog_scene_init(self, previous_scene):
        """Test LoadDialogScene initialization."""
        scene = LoadDialogScene(previous_scene=previous_scene)

        assert scene.previous_scene is previous_scene
        assert scene.dialog.dialog_text_sprite.text_box.text == 'Enter filename to load:'
        assert scene.dialog.confirm_button.name == 'Load'

    def test_load_dialog_file_selection(self, previous_scene):
        """Confirming hands the typed file name to the canvas and returns to the scene."""
        scene = _load_dialog(previous_scene)
        scene.dialog.input_box.text = 'test_file.toml'

        scene.on_confirm_event(_mouse_up((0, 0)), scene.dialog.confirm_button)

        assert previous_scene.canvas.loaded_paths == ['test_file.toml']
        assert scene.next_scene is previous_scene

    @pytest.mark.draws_frames
    def test_load_dialog_cancellation(self):
        """Releasing Escape deactivates the input box without loading anything.

        A lone release, as in ``test_input_confirmation_dialog_cancellation``.
        """
        with _dialog_on_the_stage(_load_dialog) as (stage, scene):
            assert scene.dialog.input_box.is_active is True

            stage.key_up(pygame.K_ESCAPE)

            assert scene.dialog.input_box.is_active is False
            assert stage.scene.canvas.loaded_paths == []


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestSaveDialogScene:
    """Test SaveDialogScene functionality."""

    def test_save_dialog_scene_init(self, previous_scene):
        """Test SaveDialogScene initialization."""
        scene = SaveDialogScene(previous_scene=previous_scene)

        assert scene.previous_scene is previous_scene
        assert scene.dialog.dialog_text_sprite.text_box.text == 'Enter filename to save:'
        assert scene.dialog.confirm_button.name == 'Save'

    @pytest.mark.draws_frames
    def test_save_dialog_filename_input(self):
        """A file name typed as key presses lands in the input box."""
        with _dialog_on_the_stage(_save_dialog) as (stage, scene):
            stage.type_text('new_file')

            assert scene.dialog.input_box.text == 'new_file'

    @pytest.mark.draws_frames
    def test_save_dialog_ignores_text_input_events(self, mocker):
        """TEXTINPUT events type nothing (the input box takes text from key-downs)."""
        with _dialog_on_the_stage(_save_dialog) as (stage, scene):
            text_inputs = mocker.spy(scene, 'on_text_input_event')

            for character in 'new_file':
                stage.run_frame(pygame.event.Event(pygame.TEXTINPUT, text=character))

            assert text_inputs.call_count == len('new_file')
            assert not scene.dialog.input_box.text

    def test_save_dialog_save_confirmation(self, previous_scene):
        """Confirming hands the typed file name to the canvas and returns to the scene."""
        scene = _save_dialog(previous_scene)
        scene.dialog.input_box.text = 'test_file.toml'

        scene.on_confirm_event(_mouse_up((0, 0)), scene.dialog.confirm_button)

        assert previous_scene.canvas.saved_paths == ['test_file.toml']
        assert scene.next_scene is previous_scene


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestNewCanvasDialogScene:
    """Test NewCanvasDialogScene functionality."""

    def test_new_canvas_dialog_scene_init(self, previous_scene):
        """Test NewCanvasDialogScene initialization."""
        scene = NewCanvasDialogScene(previous_scene=previous_scene)

        assert scene.previous_scene is previous_scene
        assert scene.dialog.dialog_text_sprite.text_box.text == 'Enter canvas size (WxH):'
        assert scene.dialog.confirm_button.name == 'Create'

    @pytest.mark.draws_frames
    def test_new_canvas_dialog_dimension_input(self):
        """Dimensions typed as key presses land in the input box."""
        with _dialog_on_the_stage(_new_canvas_dialog) as (stage, scene):
            stage.type_text('1024')

            assert scene.dialog.input_box.text == '1024'

    def test_new_canvas_dialog_creation_confirmation(self, previous_scene):
        """Confirming hands the dimensions to the previous scene and returns to it."""
        scene = _new_canvas_dialog(previous_scene)
        scene.dialog.input_box.text = '1024x768'

        scene.on_confirm_event(_mouse_up((0, 0)), scene.dialog.confirm_button)

        assert previous_scene.new_file_dimensions == ['1024x768']
        assert scene.next_scene is previous_scene

    def test_new_canvas_dialog_dimension_validation(self, previous_scene):
        """The dialog passes the text through as typed; the canvas validates it."""
        scene = _new_canvas_dialog(previous_scene)
        scene.dialog.input_box.text = 'invalid'

        scene.on_confirm_event(_mouse_up((0, 0)), scene.dialog.confirm_button)

        assert previous_scene.new_file_dimensions == ['invalid']


# ============================================================================
# From test_dialogs_coverage.py
# ============================================================================


class TestFileNames:
    """The dialogs use a file name as given, apart from surrounding whitespace."""

    def test_a_plain_name_is_used_as_it_is(self):
        """A plain name is the path, for a save and for a load."""
        assert _get_save_path('test.toml') == Path('test.toml')
        assert _get_load_path('test.toml') == Path('test.toml')

    def test_surrounding_whitespace_is_trimmed(self):
        """Spaces around a name are not part of the file name."""
        assert _get_save_path('  test.toml  ') == Path('test.toml')
        assert _get_load_path('  test.toml  ') == Path('test.toml')

    def test_an_examples_prefix_is_not_special_to_a_load(self):
        """'examples:' and 'example:' are ordinary characters of a name a load is given."""
        assert _get_load_path('examples:heart.toml') == Path('examples:heart.toml')
        assert _get_load_path('example:heart.toml') == Path('example:heart.toml')


class TestFileNameProblem:
    """':' in a Save name depends on the platform; the tests pass the platform explicitly."""

    @pytest.mark.parametrize(
        'filename',
        [
            'C:\\a.toml',
            'C:/a.toml',
            'C:a.toml',
            'c:\\a.toml',
            '\\\\?\\C:\\a.toml',
            '\\\\server\\share\\a.toml',
            'a.toml',
            'sprites\\a.toml',
            'C:',
            'C:\\',
            '\\\\.\\C:\\x.toml',
            '\\\\?\\UNC\\server\\share\\x.toml',
        ],
    )
    @pytest.mark.parametrize('platform', ['win32', 'cygwin'])
    def test_windows_allows_a_colon_only_in_the_drive_designator(self, filename, platform):
        """A drive (including drive-relative and extended paths) and UNC names pass."""
        assert _file_name_problem(filename, platform=platform) is None

    @pytest.mark.parametrize(
        'filename',
        [
            'foo:bar.toml',
            'examples:foo.toml',
            'C:\\a:b.toml',
            'C:a:b.toml',
            'ab:foo.toml',
            ':foo.toml',
            '\\\\server\\sh:\\a.toml',
            '\\\\?\\UNC\\server\\sh:\\a.toml',
        ],
    )
    @pytest.mark.parametrize('platform', ['win32', 'cygwin'])
    def test_windows_refuses_any_other_colon(self, filename, platform):
        """A ':' outside the drive would name an NTFS alternate data stream."""
        problem = _file_name_problem(filename, platform=platform)

        assert problem is not None
        assert "':' is only allowed after a drive letter" in problem
        assert 'alternate data stream' in problem
        assert "'examples:' prefix was removed" in problem

    def test_windows_extended_path_drive_is_pinned(self):
        """PureWindowsPath puts the extended path's drive in .drive, colon included."""
        assert PureWindowsPath('\\\\?\\C:\\a.toml').drive == '\\\\?\\C:'
        assert PureWindowsPath('C:a.toml').drive == 'C:'
        assert PureWindowsPath('C:/a.toml').drive == 'C:'

    @pytest.mark.parametrize(
        'filename', ['a:b.toml', 'examples:foo.toml', 'C:\\a.toml', 'C:/a.toml']
    )
    def test_macos_refuses_any_colon(self, filename):
        """Finder shows ':' as '/', so no ':' is accepted, not even a drive letter's."""
        problem = _file_name_problem(filename, platform='darwin')

        assert problem is not None
        assert "':' isn't allowed in a file name on macOS" in problem
        assert 'Finder shows it as' in problem
        assert "'examples:' prefix was removed" in problem

    @pytest.mark.parametrize('filename', ['a.toml', 'sprites/a.toml'])
    def test_macos_allows_a_name_without_a_colon(self, filename):
        """A plain name passes."""
        assert _file_name_problem(filename, platform='darwin') is None

    @pytest.mark.parametrize('filename', ['a:b.toml', 'examples:foo.toml', 'a.toml'])
    def test_linux_allows_a_colon(self, filename):
        """':' is a legal character on Linux."""
        assert _file_name_problem(filename, platform='linux') is None

    def test_the_browser_allows_a_colon(self):
        """Save is a download there, and the browser sanitizes the name."""
        assert _file_name_problem('a:b.toml', platform=BROWSER_PLATFORM) is None

    def test_the_default_platform_is_this_machines(self):
        """Without platform=, the helper uses sys.platform."""
        assert _file_name_problem('a:b.toml') == _file_name_problem(
            'a:b.toml', platform=sys.platform
        )


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDialogSceneSetupCleanupDismiss:
    """Test dialog scene lifecycle methods."""

    def test_input_confirmation_dialog_setup(self, previous_scene):
        """Test InputConfirmationDialogScene setup configures button callbacks."""
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        scene.setup()

        assert scene.dialog.cancel_button.callbacks == {
            'on_left_mouse_button_up_event': scene.on_cancel_event,
        }
        assert scene.dialog.confirm_button.callbacks == {
            'on_left_mouse_button_up_event': scene.on_confirm_event,
        }
        assert scene.dialog in scene.all_sprites

    def test_input_confirmation_dialog_cleanup(self, previous_scene):
        """Test InputConfirmationDialogScene cleanup sets next_scene to self."""
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        scene.next_scene = previous_scene

        scene.cleanup()

        assert scene.next_scene is None

    def test_input_confirmation_dialog_dismiss(self, previous_scene):
        """Dismiss returns to the previous scene and empties the dialog's sprites."""
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        previous_scene.next_scene = None

        scene.dismiss()

        assert scene.next_scene is previous_scene
        assert previous_scene.next_scene is None
        assert len(scene.all_sprites) == 0

    def test_input_confirmation_dialog_cancel_event(self, previous_scene):
        """Test InputConfirmationDialogScene on_cancel_event dismisses dialog."""
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )

        scene.on_cancel_event(_mouse_up((0, 0)), scene.dialog.cancel_button)

        assert scene.next_scene is previous_scene

    def test_input_confirmation_dialog_on_input_box_submit(self, previous_scene, caplog):
        """A submit from the input box is logged with the box's name and text."""
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        input_box = scene.dialog.input_box
        input_box.name = 'TestInput'
        input_box.text = 'test value'

        with caplog.at_level(logging.INFO, logger='game.ui.dialogs'):
            scene.on_input_box_submit_event(input_box)

        assert 'Got text input from: TestInput: test value' in caplog.text
        assert scene.next_scene is None

    def test_an_input_box_given_the_scenes_submit_handler_reaches_it(self, previous_scene, caplog):
        """The box's own submit reaches the scene's handler, its on_submit (BUGS.md #178 item 12).

        The box called the handler with event=, and the scene's takes control: TypeError.
        """
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        input_box = scene.dialog.input_box
        input_box.name = 'TestInput'
        input_box.text = 'test value'
        input_box.on_submit = scene.on_input_box_submit_event

        with caplog.at_level(logging.INFO, logger='game.ui.dialogs'):
            input_box.on_input_box_submit_event(
                KeyEvent(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode='\r', scancode=40)
            )

        assert 'Got text input from: TestInput: test value' in caplog.text

    @pytest.mark.draws_frames
    def test_input_confirmation_dialog_mouse_button_up(self, mocker):
        """A mouse release in the active dialog gives its input box the keys back.

        A lone release (its press made before the dialog came up), which the engine hands the
        active scene.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            scene.dialog.input_box.deactivate()
            released = mocker.spy(scene, 'on_mouse_button_up_event')

            stage.mouse_up((0, 0))

            assert released.call_count == 1
            assert scene.dialog.input_box.is_active is True

    @pytest.mark.draws_frames
    def test_a_click_on_cancel_hands_back_with_no_focus_and_no_leak(
        self, mocker, game_input_scenario
    ):
        """A click on Cancel: the game is back, the box has let go and the settings are the game's.

        The click's release reaches the dialog while it is still the active scene (scenes change
        at the frame's end), so its box takes the keys back and the dialog's cleanup lets go of
        them; the kept test below covers the release reaching a dialog already left.
        """
        with _dialog_over_a_game_with_its_input_settings(
            _input_confirmation_dialog, mocker=mocker, scenario=game_input_scenario
        ) as (stage, scene, game_input):
            released = mocker.spy(scene, 'on_mouse_button_up_event')

            stage.click(scene.dialog.cancel_button.rect.center)

            assert released.call_count == 1
            assert stage.manager.active_scene is stage.scene
            assert scene.dialog.input_box.is_active is False
            assert held_input_focus_names() == []
            assert game_input.current_scenario() == game_input.scenario

    def test_the_mouse_up_after_the_hand_back_does_not_focus_the_box_again(
        self, previous_scene, game_input
    ):
        """The click on Cancel ends in the dialog after it handed back: no focus, no leak.

        Kept as a call of the handler: the engine hands a release only to the active scene, and
        the click on Cancel ends while the dialog still is (scenes change between frames), so a
        release reaching a dialog already left is a state no frame delivers. The guard in
        ``_give_the_box_back_the_keys`` is for it.
        """
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        scene.scene_manager.switch_to_scene(scene)
        scene.on_cancel_event(event=_mouse_up((0, 0)), trigger=scene)
        scene.scene_manager.switch_to_scene(previous_scene)

        scene.on_mouse_button_up_event(_mouse_up((0, 0)))

        assert scene.dialog.input_box.is_active is False
        assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.draws_frames
    def test_input_confirmation_dialog_key_up_tab_activates(self):
        """Releasing Tab with the input box inactive activates it (a lone release, as above)."""
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            scene.dialog.input_box.deactivate()

            stage.key_up(pygame.K_TAB)

            assert scene.dialog.input_box.is_active is True

    @pytest.mark.draws_frames
    def test_input_confirmation_dialog_key_up_active_input(self):
        """A key-up while the input box is active goes to the dialog's input box."""
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            assert scene.dialog.input_box.is_active is True

            # The input box deactivates on Escape's release: proof the key-up reached it
            stage.key_up(pygame.K_ESCAPE)

            assert scene.dialog.input_box.is_active is False

    @pytest.mark.draws_frames
    def test_input_confirmation_dialog_key_down_active_input(self):
        """A key-down while the input box is active types into the dialog's input box."""
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            stage.type_key(pygame.K_a, unicode='a')

            assert scene.dialog.input_box.text == 'a'

    @pytest.mark.draws_frames
    def test_input_confirmation_dialog_key_down_inactive_input(self, mocker):
        """BUGS.md #41: an unhandled key-down reaches the base key-down handler, not key-up.

        The base key-down handler acts on no key (Q quits on its release, BUGS.md #203); the
        base key-up handler quits (posts QUIT) only on the release of a recorded press.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            scene.dialog.input_box.deactivate()
            pygame.event.clear(eventtype=pygame.QUIT)
            pressed = mocker.spy(scene, 'on_key_down_event')

            # Pressed only: Q's release would quit, as it should
            stage.key_down(pygame.K_q)

            assert pressed.call_count == 1
            assert pygame.event.get(eventtype=pygame.QUIT) == []
            assert stage.manager.quit_requested is False
            assert not scene.dialog.input_box.text


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteAnimationDialogScene:
    """Test DeleteAnimationDialogScene."""

    def test_delete_animation_dialog_initialization(self, previous_scene):
        """Test DeleteAnimationDialogScene initialization."""
        calls = []

        def confirm_callback():
            calls.append('confirm')

        def cancel_callback():
            calls.append('cancel')

        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            on_confirm_callback=confirm_callback,
            on_cancel_callback=cancel_callback,
            groups=pygame.sprite.LayeredDirty(),
        )
        assert dialog.animation_name == 'idle'
        assert dialog.on_confirm_callback is confirm_callback
        assert dialog.on_cancel_callback is cancel_callback
        message = "Type 'idle' to confirm deletion:"
        assert dialog.dialog.dialog_text_sprite.text_box.text == message
        assert dialog.dialog.rect.size == (500, 200)
        assert (
            dialog.dialog.rect.center
            == required(pygame.display.get_surface(), what='the display').get_rect().center
        )
        assert calls == []

    def test_delete_animation_confirm_matching_name(self, previous_scene):
        """Typing the animation's name and confirming deletes it and returns to the scene."""
        calls = []
        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            on_confirm_callback=lambda: calls.append('confirm'),
            groups=pygame.sprite.LayeredDirty(),
        )
        dialog.dialog.input_box.text = 'idle'

        dialog.on_confirm_event(_mouse_up((0, 0)))

        assert calls == ['confirm']
        assert dialog.scene_manager.active_scene is previous_scene

    @pytest.mark.expected_log(
        'WARNING', 'game.ui.dialogs', "Typed name 'wrong' does not match 'idle'"
    )
    def test_delete_animation_confirm_non_matching_name(self, previous_scene):
        """Test confirm with non-matching name clears input."""
        calls = []
        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            on_confirm_callback=lambda: calls.append('confirm'),
            groups=pygame.sprite.LayeredDirty(),
        )
        dialog.dialog.input_box.text = 'wrong'

        dialog.on_confirm_event(_mouse_up((0, 0)))

        assert calls == []
        input_box = dialog.dialog.input_box  # read after the confirm, which cleared it
        assert not input_box.text
        assert dialog.scene_manager.active_scene is not previous_scene

    def test_delete_animation_cancel_with_callback(self, previous_scene):
        """Test cancel event calls cancel callback."""
        calls = []
        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            on_confirm_callback=lambda: calls.append('confirm'),
            on_cancel_callback=lambda: calls.append('cancel'),
            groups=pygame.sprite.LayeredDirty(),
        )

        dialog.on_cancel_event(_mouse_up((0, 0)))

        assert calls == ['cancel']
        assert dialog.scene_manager.active_scene is previous_scene

    def test_delete_animation_cancel_without_callback(self, previous_scene):
        """Cancelling without a cancel callback still returns to the previous scene."""
        calls = []
        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            on_confirm_callback=lambda: calls.append('confirm'),
            on_cancel_callback=None,
            groups=pygame.sprite.LayeredDirty(),
        )

        dialog.on_cancel_event(_mouse_up((0, 0)))

        assert calls == []
        assert dialog.scene_manager.active_scene is previous_scene

    @pytest.mark.draws_frames
    def test_delete_animation_key_down_active_input(self):
        """A key-down while the input box is active types into it."""
        with _dialog_on_the_stage(_delete_animation_dialog) as (stage, dialog):
            stage.type_key(pygame.K_a, unicode='a')

            assert dialog.dialog.input_box.text == 'a'

    @pytest.mark.draws_frames
    def test_delete_animation_key_up_active_input(self):
        """A key-up while the input box is active reaches it (Escape deactivates it).

        A lone release (Escape's press would cancel the dialog), which the engine hands the
        active scene.
        """
        with _dialog_on_the_stage(_delete_animation_dialog) as (stage, dialog):
            assert dialog.dialog.input_box.is_active is True

            stage.key_up(pygame.K_ESCAPE)

            assert dialog.dialog.input_box.is_active is False

    @pytest.mark.draws_frames
    def test_delete_animation_key_up_tab_activates(self):
        """Releasing Tab with the input box inactive activates it (a lone release)."""
        with _dialog_on_the_stage(_delete_animation_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()

            stage.key_up(pygame.K_TAB)

            assert dialog.dialog.input_box.is_active is True


def _create_delete_frame_dialog(previous_scene, *, confirm_callback, cancel_callback=None):
    """Create a DeleteFrameDialogScene for frame 0 of 'idle'.

    Returns:
        DeleteFrameDialogScene: The dialog scene.
    """
    return DeleteFrameDialogScene(
        previous_scene=previous_scene,
        animation_name='idle',
        frame_index=0,
        on_confirm_callback=confirm_callback,
        on_cancel_callback=cancel_callback,
        groups=pygame.sprite.LayeredDirty(),
    )


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteFrameDialogScene:
    """Test DeleteFrameDialogScene."""

    def test_delete_frame_dialog_initialization(self, previous_scene):
        """The dialog asks about the frame and adds a second label below the first."""
        dialog = _create_delete_frame_dialog(previous_scene, confirm_callback=lambda: None)

        assert dialog.animation_name == 'idle'
        assert dialog.frame_index == 0
        first_label = dialog.dialog.dialog_text_sprite
        assert first_label.text_box.text == "Delete this frame from 'idle'?"
        assert dialog.second_label.text == "Type 'YES' to confirm:"
        assert dialog.second_label.rect.x == first_label.rect.x
        assert dialog.second_label.rect.y == first_label.rect.y + 30
        assert dialog.second_label.background_color == first_label.background_color
        assert dialog.second_label in dialog.all_sprites

    def test_delete_frame_second_label_draws_its_text(self, previous_scene):
        """The second label renders its prompt with the real font."""
        dialog = _create_delete_frame_dialog(previous_scene, confirm_callback=lambda: None)
        label = dialog.second_label

        label.update()

        rgb_pixels = pygame.surfarray.array3d(label.image)
        background = rgb_pixels[0, 0]
        assert (rgb_pixels != background).any(axis=2).sum() > 0

    def test_delete_frame_confirm_yes(self, previous_scene):
        """Typing YES and confirming deletes the frame and returns to the scene."""
        calls = []
        dialog = _create_delete_frame_dialog(
            previous_scene, confirm_callback=lambda: calls.append('confirm')
        )
        dialog.dialog.input_box.text = 'YES'

        dialog.on_confirm_event(_mouse_up((0, 0)))

        assert calls == ['confirm']
        assert dialog.scene_manager.active_scene is previous_scene

    @pytest.mark.expected_log('WARNING', 'game.ui.dialogs', "Typed text 'no' does not match 'YES'")
    def test_delete_frame_confirm_wrong_text(self, previous_scene):
        """Test confirm with wrong text clears input."""
        calls = []
        dialog = _create_delete_frame_dialog(
            previous_scene, confirm_callback=lambda: calls.append('confirm')
        )
        dialog.dialog.input_box.text = 'no'

        dialog.on_confirm_event(_mouse_up((0, 0)))

        assert calls == []
        input_box = dialog.dialog.input_box  # read after the confirm, which cleared it
        assert not input_box.text
        assert dialog.scene_manager.active_scene is not previous_scene

    def test_delete_frame_cancel(self, previous_scene):
        """Test cancel event on delete frame dialog."""
        calls = []
        dialog = _create_delete_frame_dialog(
            previous_scene,
            confirm_callback=lambda: calls.append('confirm'),
            cancel_callback=lambda: calls.append('cancel'),
        )

        dialog.on_cancel_event(_mouse_up((0, 0)))

        assert calls == ['cancel']
        assert dialog.scene_manager.active_scene is previous_scene

    @pytest.mark.draws_frames
    def test_delete_frame_key_down_active(self):
        """A key-down while the input box is active types into it."""
        with _dialog_on_the_stage(_delete_frame_dialog) as (stage, dialog):
            stage.type_key(pygame.K_y, unicode='Y', modifiers=pygame.KMOD_LSHIFT)

            assert dialog.dialog.input_box.text == 'Y'

    @pytest.mark.draws_frames
    def test_delete_frame_key_up_active(self):
        """A key-up while the input box is active reaches it (Escape deactivates it).

        A lone release (Escape's press would cancel the dialog), which the engine hands the
        active scene.
        """
        with _dialog_on_the_stage(_delete_frame_dialog) as (stage, dialog):
            assert dialog.dialog.input_box.is_active is True

            stage.key_up(pygame.K_ESCAPE)

            assert dialog.dialog.input_box.is_active is False

    @pytest.mark.draws_frames
    def test_delete_frame_key_up_tab_inactive(self):
        """Releasing Tab with the input box inactive activates it (a lone release)."""
        with _dialog_on_the_stage(_delete_frame_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()

            stage.key_up(pygame.K_TAB)

            assert dialog.dialog.input_box.is_active is True


# ============================================================================
# From test_dialogs_deeper_coverage.py
# ============================================================================


class TestNewCanvasDialogConfirm:
    """Test NewCanvasDialogScene.on_confirm_event."""

    def test_confirm_calls_on_new_file_event(self, previous_scene):
        """Test confirm event calls previous scene's on_new_file_event."""
        dialog = _new_canvas_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = '16x16'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.new_file_dimensions == ['16x16']


class TestLoadDialogConfirm:
    """Test LoadDialogScene.on_confirm_event."""

    def test_confirm_calls_on_load_file_event(self, previous_scene):
        """Test confirm event calls canvas on_load_file_event."""
        dialog = _load_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'test.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.loaded_paths == ['test.toml']

    def test_confirm_loads_a_sprite_by_its_path(self, previous_scene, tmp_path):
        """Test confirm event hands the canvas the path of a sprite file."""
        sprite_path = tmp_path / 'static.toml'
        shutil.copy(
            Path(__file__).resolve().parents[1] / 'fixtures' / 'sprites' / 'static.toml',
            sprite_path,
        )
        dialog = _load_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = str(sprite_path)

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.loaded_paths == [str(sprite_path)]

    def test_an_examples_prefixed_name_is_loaded_as_an_ordinary_name(self, previous_scene):
        """'examples:heart.toml' reaches the canvas as given, which reports it missing."""
        dialog = _load_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'examples:heart.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.loaded_paths == ['examples:heart.toml']


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestSaveDialogConfirm:
    """Test SaveDialogScene.on_confirm_event."""

    @pytest.fixture
    def macos_rules(self, mocker):
        """Make the dialog apply macOS's rule, wherever the tests run.

        The dialog uses this machine's platform, where a ':' may be legal (Linux), so the helper is
        patched to be called with platform='darwin' (sys.platform itself is left alone).
        """
        real_file_name_problem = _file_name_problem
        mocker.patch(
            'glitchygames.ui.dialogs._file_name_problem',
            side_effect=lambda filename: real_file_name_problem(filename, platform='darwin'),
        )

    def test_confirm_calls_on_save_file_event(self, previous_scene):
        """Test confirm event calls canvas on_save_file_event."""
        dialog = _save_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.saved_paths == ['output.toml']

    @pytest.mark.parametrize('filename', ['examples:star.toml', 'sprites/a:b.toml'])
    def test_a_name_with_a_colon_is_refused_and_nothing_is_saved(
        self, previous_scene, filename, macos_rules
    ):
        """A ':' name shows the reason, saves nothing, hands nothing over; the dialog stays open."""
        user_files = _RecordingUserFiles()
        install_user_files(user_files=user_files)
        previous_scene.debug_text = _RecordingDebugText()
        dialog = _save_dialog(
            previous_scene,
            on_error=_show_in_debug_text(previous_scene),
            groups=pygame.sprite.LayeredDirty(),
        )
        dialog.dialog.input_box.text = filename

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.saved_paths == []
        assert not user_files.saved_files
        assert "':' isn't allowed in a file name on macOS" in previous_scene.debug_text.text
        assert dialog.next_scene is None

    def test_a_refused_name_writes_no_file(
        self, previous_scene, tmp_path, monkeypatch, macos_rules
    ):
        """Nothing is created in the working directory for a refused name."""
        monkeypatch.chdir(tmp_path)
        dialog = _save_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'examples:star.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert list(tmp_path.iterdir()) == []

    def test_a_refused_name_without_a_debug_text_keeps_the_dialog_open(
        self, previous_scene, macos_rules
    ):
        """A scene with no debug text box still keeps the dialog open without saving."""
        dialog = _save_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'examples:star.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.saved_paths == []
        assert dialog.next_scene is None

    def test_a_refused_name_stays_editable_with_the_reason_in_the_prompt(
        self, previous_scene, macos_rules
    ):
        """The refused name is kept for retyping and the prompt says why (BUGS.md #231)."""
        dialog = SaveDialogScene(previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'examples:star.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert dialog.dialog.input_box.text == 'examples:star.toml'
        assert dialog.dialog.input_box in dialog.all_sprites
        assert dialog.dialog.dialog_text_sprite.text_box.text == REFUSED_FILE_NAME_PROMPT

    def test_a_corrected_name_saves_after_a_refusal(self, previous_scene, macos_rules):
        """After a refusal, the name corrected in place saves and closes the dialog."""
        dialog = _save_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'examples:star.toml'
        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        dialog.dialog.input_box.text = 'star.toml'
        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.canvas.saved_paths == ['star.toml']
        assert dialog.next_scene is previous_scene

    def test_without_user_files_nothing_is_handed_over(self, previous_scene):
        """On the desktop the saved file is already the player's own."""
        dialog = _save_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert installed_user_files() is None
        assert previous_scene.canvas.saved_paths == ['output.toml']

    def test_with_user_files_the_saved_file_is_handed_to_the_player(self, previous_scene):
        """In a browser the saved file goes to the player (a download)."""
        user_files = _RecordingUserFiles()
        install_user_files(user_files=user_files)
        dialog = _save_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert user_files.saved_files == [Path('output.toml')]

    @pytest.mark.parametrize('save_error', [OSError('disk full'), ValueError('bad'), KeyError('k')])
    def test_a_failed_save_returns_to_the_editor_and_is_not_handed_over(
        self, previous_scene, save_error
    ):
        """A failed save closes the dialog with the error shown, not the editor (BUGS.md #217)."""
        user_files = _RecordingUserFiles()
        install_user_files(user_files=user_files)
        previous_scene.canvas.save_error = save_error
        messages = []
        dialog = _save_dialog(
            previous_scene, groups=pygame.sprite.LayeredDirty(), on_error=messages.append
        )
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        # Dismissed: the dialog switches back to the scene it came from
        assert dialog.next_scene is previous_scene
        assert not user_files.saved_files

    def test_a_failed_hand_over_is_shown_like_a_failed_save_not_a_crash(self, previous_scene):
        """The browser could not hand the saved file over: the error is shown, the dialog closes.

        It used to run after the save's try, so it reached the engine's crash boundary instead
        (bugs/2026-12-13-browser-failed-file-open-is-silent.md, review M-1). Not reported as
        saved: the player has no copy.
        """
        install_user_files(user_files=_RefusingUserFiles())
        previous_scene.debug_text = _RecordingDebugText()
        saved_notices = []
        dialog = _save_dialog(
            previous_scene,
            on_error=_show_in_debug_text(previous_scene),
            groups=pygame.sprite.LayeredDirty(),
            on_saved=lambda: saved_notices.append(True),
        )
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert previous_scene.debug_text.text == (
            'Error saving output.toml: the browser could not start the download of output.toml'
        )
        assert dialog.next_scene is previous_scene
        assert saved_notices == []


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteAnimationDialogSetup:
    """Test DeleteAnimationDialogScene.setup method."""

    def test_setup_configures_buttons_and_activates_input(self, previous_scene):
        """Test setup configures button callbacks and activates input box."""
        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='walk',
            on_confirm_callback=lambda: None,
            groups=pygame.sprite.LayeredDirty(),
        )
        dialog.dialog.input_box.deactivate()

        dialog.setup()

        assert dialog.dialog.cancel_button.callbacks == {
            'on_left_mouse_button_up_event': dialog.on_cancel_event,
        }
        assert dialog.dialog.confirm_button.callbacks == {
            'on_left_mouse_button_up_event': dialog.on_confirm_event,
        }
        assert dialog.dialog in dialog.all_sprites
        assert dialog.dialog.input_box.is_active is True

    @pytest.mark.draws_frames
    def test_key_down_inactive_calls_super(self, mocker):
        """A key-down with the input box inactive reaches the base handler (no quit on press)."""
        with _dialog_on_the_stage(_delete_animation_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()
            pygame.event.clear(eventtype=pygame.QUIT)
            pressed = mocker.spy(dialog, 'on_key_down_event')

            # Pressed only: Q's release would quit, as it should
            stage.key_down(pygame.K_q)

            # Q quits on its release (BUGS.md #203: its press set a flag nothing read)
            assert pressed.call_count == 1
            assert pygame.event.get(eventtype=pygame.QUIT) == []
            assert stage.manager.quit_requested is False
            assert not dialog.dialog.input_box.text

    @pytest.mark.draws_frames
    def test_key_up_non_tab_inactive_calls_super(self):
        """A non-Tab key-up with the input box inactive reaches the base handler.

        The base handler consumes the key's recorded press and leaves the input box inactive.
        """
        with _dialog_on_the_stage(_delete_animation_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()
            stage.key_down(pygame.K_a)
            assert pygame.K_a in dialog._keys_pressed_in_scene

            stage.key_up(pygame.K_a)

            assert pygame.K_a not in dialog._keys_pressed_in_scene
            assert dialog.dialog.input_box.is_active is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteFrameDialogSetup:
    """Test DeleteFrameDialogScene.setup method."""

    def test_setup_configures_buttons_and_activates_input(self, previous_scene):
        """Test setup configures button callbacks and activates input box."""
        dialog = _create_delete_frame_dialog(previous_scene, confirm_callback=lambda: None)
        dialog.dialog.input_box.deactivate()

        dialog.setup()

        assert dialog.dialog.cancel_button.callbacks == {
            'on_left_mouse_button_up_event': dialog.on_cancel_event,
        }
        assert dialog.dialog.confirm_button.callbacks == {
            'on_left_mouse_button_up_event': dialog.on_confirm_event,
        }
        assert dialog.dialog in dialog.all_sprites
        assert dialog.dialog.input_box.is_active is True

    def test_cancel_without_callback(self, previous_scene):
        """Cancelling without a cancel callback still returns to the previous scene."""
        dialog = _create_delete_frame_dialog(previous_scene, confirm_callback=lambda: None)

        dialog.on_cancel_event(_mouse_up((0, 0)))

        assert dialog.scene_manager.active_scene is previous_scene

    @pytest.mark.draws_frames
    def test_key_down_inactive_calls_super(self, mocker):
        """A key-down with the input box inactive reaches the base handler (no quit on press)."""
        with _dialog_on_the_stage(_delete_frame_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()
            pygame.event.clear(eventtype=pygame.QUIT)
            pressed = mocker.spy(dialog, 'on_key_down_event')

            # Pressed only: Q's release would quit, as it should
            stage.key_down(pygame.K_q)

            # Q quits on its release (BUGS.md #203: its press set a flag nothing read)
            assert pressed.call_count == 1
            assert pygame.event.get(eventtype=pygame.QUIT) == []
            assert stage.manager.quit_requested is False
            assert not dialog.dialog.input_box.text

    @pytest.mark.draws_frames
    def test_key_up_non_tab_inactive_calls_super(self):
        """A non-Tab key-up with the input box inactive reaches the base handler.

        The base handler consumes the key's recorded press and leaves the input box inactive.
        """
        with _dialog_on_the_stage(_delete_frame_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()
            stage.key_down(pygame.K_a)
            assert pygame.K_a in dialog._keys_pressed_in_scene

            stage.key_up(pygame.K_a)

            assert pygame.K_a not in dialog._keys_pressed_in_scene
            assert dialog.dialog.input_box.is_active is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputConfirmationDialogGroupsNone:
    """Test InputConfirmationDialogScene with groups=None (line 156)."""

    def test_groups_none_creates_default_layered_dirty(self, previous_scene):
        """Test InputConfirmationDialogScene creates LayeredDirty when groups=None."""
        dialog = InputConfirmationDialogScene(previous_scene=previous_scene, groups=None)

        assert isinstance(dialog.all_sprites, pygame.sprite.LayeredDirty)
        assert dialog.dialog.input_box in dialog.all_sprites


class TestDismissWithPreviousSceneSprites:
    """Test dismiss() iterating previous_scene.all_sprites (line 226)."""

    def test_dismiss_marks_previous_scene_sprites_dirty(self, previous_scene):
        """Test dismiss forces redraw on previous scene sprites."""
        (sprite,) = previous_scene.all_sprites.sprites()
        assert sprite.dirty == 0
        dialog = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )

        dialog.dismiss()

        assert sprite.dirty == 1

    def test_dismiss_keeps_a_pinned_previous_scene_sprite_pinned(self, previous_scene):
        """A previous scene's sprite at dirty 2 is still redrawn every frame after the dialog.

        bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md
        """
        (sprite,) = previous_scene.all_sprites.sprites()
        sprite.dirty = 2
        dialog = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )

        dialog.dismiss()

        assert sprite.dirty == 2


class TestBaseOnConfirmEventIsinstance:
    """Test InputConfirmationDialogScene.on_confirm_event isinstance branches (lines 242-254)."""

    def test_base_confirm_event_no_subclass_match(self, previous_scene):
        """The base dialog's confirm only dismisses: it hands nothing to the canvas."""
        dialog = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )
        dialog.dialog.input_box.text = 'test.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert dialog.next_scene is previous_scene
        assert previous_scene.canvas.loaded_paths == []
        assert previous_scene.canvas.saved_paths == []
        assert previous_scene.new_file_dimensions == []


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDialogKeyUpElseBranch:
    """Test InputConfirmationDialogScene.on_key_up_event else branch (line 289)."""

    @pytest.mark.draws_frames
    def test_key_up_non_tab_inactive_calls_super(self):
        """A non-Tab key-up with the input box inactive reaches the base handler.

        The base handler consumes the key's recorded press and leaves the input box inactive.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, dialog):
            dialog.dialog.input_box.deactivate()
            stage.key_down(pygame.K_a)
            assert pygame.K_a in dialog._keys_pressed_in_scene

            stage.key_up(pygame.K_a)

            assert pygame.K_a not in dialog._keys_pressed_in_scene
            assert dialog.dialog.input_box.is_active is False


class TestADialogTakesNoWheelNotchAsAClick:
    """A notch over a dialog takes no keys from its box, in every dialog the engine has.

    bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md
    """

    def test_every_dialog_scene_says_so(self):
        """Each dialog scene of the module, so a new one fails until it says so."""
        dialog_scenes = {
            dialog_class
            for _, dialog_class in inspect.getmembers(dialogs, predicate=inspect.isclass)
            if issubclass(dialog_class, Scene) and dialog_class.__module__ == dialogs.__name__
        }
        assert {
            InputConfirmationDialogScene,
            DeleteAnimationDialogScene,
            DeleteFrameDialogScene,
            ConfirmationDialogScene,
        } <= dialog_scenes

        taking_notches = {scene for scene in dialog_scenes if scene.WHEEL_NOTCHES_ARE_CLICKS}

        assert taking_notches == set()

    def test_a_games_own_dialog_says_so_too_unless_it_says_otherwise(self):
        """A subclass inherits the answer, and may give its own."""

        class GameDialog(ConfirmationDialogScene):
            pass

        class ScrollingDialog(ConfirmationDialogScene):
            WHEEL_NOTCHES_ARE_CLICKS = True

        assert GameDialog.WHEEL_NOTCHES_ARE_CLICKS is False
        assert ScrollingDialog.WHEEL_NOTCHES_ARE_CLICKS is True


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDialogSubclassGroupsNone:
    """Test groups=None branches in dialog subclasses (lines 331, 380, 431, 482, 600)."""

    def test_new_canvas_dialog_groups_none(self, previous_scene):
        """Test NewCanvasDialogScene creates LayeredDirty when groups=None (line 331)."""
        dialog = NewCanvasDialogScene(previous_scene=previous_scene, groups=None)
        assert isinstance(dialog.all_sprites, pygame.sprite.LayeredDirty)

    def test_load_dialog_groups_none(self, previous_scene):
        """Test LoadDialogScene creates LayeredDirty when groups=None (line 380)."""
        dialog = LoadDialogScene(previous_scene=previous_scene, groups=None)
        assert isinstance(dialog.all_sprites, pygame.sprite.LayeredDirty)

    def test_save_dialog_groups_none(self, previous_scene):
        """Test SaveDialogScene creates LayeredDirty when groups=None (line 431)."""
        dialog = SaveDialogScene(previous_scene=previous_scene, groups=None)
        assert isinstance(dialog.all_sprites, pygame.sprite.LayeredDirty)

    def test_delete_animation_dialog_groups_none(self, previous_scene):
        """Test DeleteAnimationDialogScene creates LayeredDirty when groups=None (line 482)."""
        dialog = DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='walk',
            on_confirm_callback=lambda: None,
            groups=None,
        )
        assert isinstance(dialog.all_sprites, pygame.sprite.LayeredDirty)
        assert dialog.dialog.input_box in dialog.all_sprites

    def test_delete_frame_dialog_groups_none(self, previous_scene):
        """Test DeleteFrameDialogScene creates LayeredDirty when groups=None (line 600)."""
        dialog = DeleteFrameDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            frame_index=0,
            on_confirm_callback=lambda: None,
            groups=None,
        )
        assert isinstance(dialog.all_sprites, pygame.sprite.LayeredDirty)
        assert dialog.second_label in dialog.all_sprites


# ============================================================================
# ConfirmationDialogScene: a question with a row of choices (keyboard, controller, mouse)
# ============================================================================


class _RecordingChoices:
    """The choices' actions: each notes its label when chosen, and returns its next scene."""

    def __init__(self, next_scenes=None):
        self.chosen = []
        self.next_scenes = next_scenes or {}

    def choice(self, label):
        """Return a ConfirmationChoice that records its label.

        Returns:
            ConfirmationChoice: The choice.
        """

        def on_choose():
            self.chosen.append(label)
            return self.next_scenes.get(label)

        return ConfirmationChoice(label=label, on_choose=on_choose)


def _confirmation_dialog(previous_scene, choices=None, *, default_choice=0, cancel_choice=2):
    """A quit-style confirmation dialog over the previous scene: Save..., Quit, Cancel.

    Returns:
        tuple: The dialog and the recording choices.
    """
    recording = choices or _RecordingChoices()
    dialog = ConfirmationDialogScene(
        previous_scene=previous_scene,
        title='Quit?',
        message='There are changes that are not saved.',
        choices=[
            recording.choice('Save...'),
            recording.choice('Quit without saving'),
            recording.choice('Cancel'),
        ],
        default_choice=default_choice,
        cancel_choice=cancel_choice,
        groups=pygame.sprite.LayeredDirty(),
    )
    return dialog, recording


@contextlib.contextmanager
def _confirmation_dialog_on_the_stage(choices=None, **stage_options):
    """Run the stage, then show the quit-style confirmation dialog over it.

    Args:
        choices: The recording choices, or None for new ones.
        stage_options: ``running_widgets``' options (stand-in devices and their input mode).

    Yields:
        tuple: The running stage, the dialog and the recording choices.
    """
    recording = choices or _RecordingChoices()
    with _dialog_on_the_stage(
        lambda previous: _confirmation_dialog(previous, recording)[0], **stage_options
    ) as (stage, dialog):
        yield stage, dialog, recording


def _draw_dialog(dialog):
    """Draw the dialog's sprites on the display over the marker color.

    Returns:
        pygame.Surface: The display.
    """
    screen = required(pygame.display.get_surface(), what='the display')
    background = pygame.Surface(screen.get_size())
    background.fill(MARKER_COLOR)
    dialog.all_sprites.update()
    dialog.all_sprites.draw(screen, bgd=background)
    return screen


def _button_fill_at(screen, rect):
    """The color just inside a button's border, clear of its label.

    Returns:
        tuple: The (red, green, blue) color.
    """
    return _rgb_at(screen, (rect.x + 3, rect.y + 3))


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestConfirmationDialogScene:
    """The confirmation dialog: drawn over the previous scene, answered by key, pad or mouse."""

    @pytest.mark.draws_frames
    def test_the_dialog_draws_its_panel_its_text_and_its_buttons_with_the_default_focused(
        self, previous_scene
    ):
        """The panel, a lit title and message, and the default button filled as focused."""
        dialog, _ = _confirmation_dialog(previous_scene)
        dialog.setup()

        screen = _draw_dialog(dialog)

        panel_rect = dialog.panel.rect
        assert _rgb_at(screen, panel_rect.topleft) == CONFIRMATION_BORDER_COLOR
        assert _rgb_at(screen, (panel_rect.left + 3, panel_rect.top + 3)) == (
            CONFIRMATION_PANEL_COLOR
        )
        assert _rgb_at(screen, (panel_rect.left - 1, panel_rect.top)) == MARKER_COLOR
        assert panel_rect.center == screen.get_rect().center
        button_rects = dialog.panel.button_rects_on_screen()
        assert len(button_rects) == 3
        assert _button_fill_at(screen, button_rects[0]) == CONFIRMATION_FOCUSED_BUTTON_COLOR
        assert _button_fill_at(screen, button_rects[1]) == CONFIRMATION_BUTTON_COLOR
        assert _button_fill_at(screen, button_rects[2]) == CONFIRMATION_BUTTON_COLOR
        for button_rect in button_rects:
            assert panel_rect.contains(button_rect)
            assert _text_pixel_count(screen, button_rect) > 0
        text_area = pygame.Rect(
            panel_rect.left, panel_rect.top, panel_rect.width, button_rects[0].top - panel_rect.top
        )
        assert _text_pixel_count(screen, text_area) > 0

    def test_the_texts_follow_font_size(self, previous_scene, mocker):
        """The title, message and labels are sized from --font-size, as every engine font is."""
        small = _confirmation_dialog(previous_scene)[0].panel
        mocker.patch.dict(FontManager.OPTIONS, {'font_size': 28})

        large = _confirmation_dialog(previous_scene)[0].panel

        assert large.rect.width > small.rect.width
        assert large.rect.height > small.rect.height
        assert _text_pixel_count(large.image, large.image.get_rect()) > _text_pixel_count(
            small.image, small.image.get_rect()
        )

    def test_the_buttons_sit_in_one_row_without_overlapping(self, previous_scene):
        """Each button is wide enough for its label and they do not overlap."""
        dialog, _ = _confirmation_dialog(previous_scene)

        button_rects = dialog.panel.button_rects_on_screen()

        assert len({button_rect.top for button_rect in button_rects}) == 1
        for left, right in itertools.pairwise(button_rects):
            assert left.right < right.left

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('keys', 'focused'),
        [
            ([pygame.K_RIGHT], 1),
            ([pygame.K_TAB], 1),
            ([pygame.K_RIGHT, pygame.K_RIGHT, pygame.K_RIGHT], 0),
            ([pygame.K_LEFT], 2),
            ([pygame.K_RIGHT, pygame.K_LEFT], 0),
        ],
    )
    def test_arrows_and_tab_move_the_focus_round_the_row(self, keys, focused):
        """Right and Tab move to the next button, Left to the one before, wrapping round."""
        with _confirmation_dialog_on_the_stage() as (stage, dialog, recording):
            for key in keys:
                stage.type_key(key)

            assert dialog.focused_choice == focused
            button_rects = dialog.panel.button_rects_on_screen()
            for index, button_rect in enumerate(button_rects):
                expected = (
                    CONFIRMATION_FOCUSED_BUTTON_COLOR
                    if index == focused
                    else CONFIRMATION_BUTTON_COLOR
                )
                # Just inside the button's border, clear of its label (``_button_fill_at``)
                assert stage.screen_rgb((button_rect.x + 3, button_rect.y + 3)) == expected
            assert recording.chosen == []
            assert dialog.next_scene is None

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE])
    def test_enter_or_space_chooses_the_focused_button_and_returns(self, key):
        """The focused choice's action runs once, and the dialog goes back to the scene below."""
        with _confirmation_dialog_on_the_stage() as (stage, _, recording):
            stage.type_key(pygame.K_RIGHT)

            stage.type_key(key)

            assert recording.chosen == ['Quit without saving']
            # The scene manager went where the dialog's next_scene said, at the frame's end
            assert stage.manager.active_scene is stage.scene
            assert stage.scene.next_scene is None

    def test_a_choice_clears_the_request_of_the_scene_below(self, previous_scene):
        """Choosing clears the scene below's request for the dialog, or it would come straight back.

        ``choose`` is not an input handler: it is called directly, with the request still
        standing, as it does when the dialog was opened without the scene manager consuming it.
        On the running stage (the test above) the scene manager has already cleared the request
        as it switched to the dialog, so only this test can see the clear.
        """
        dialog, recording = _confirmation_dialog(previous_scene)
        previous_scene.next_scene = dialog
        assert previous_scene.next_scene is dialog

        dialog.choose(index=1)

        assert recording.chosen == ['Quit without saving']
        assert previous_scene.next_scene is None
        assert dialog.next_scene is previous_scene

    @pytest.mark.draws_frames
    def test_escape_chooses_the_cancel_button_wherever_the_focus_is(self):
        """Esc is the cancel choice, not the focused one."""
        with _confirmation_dialog_on_the_stage() as (stage, _, recording):
            stage.type_key(pygame.K_ESCAPE)

            assert recording.chosen == ['Cancel']
            # The scene manager went where the dialog's next_scene said, at the frame's end
            assert stage.manager.active_scene is stage.scene

    @pytest.mark.draws_frames
    def test_a_choice_that_names_a_next_scene_goes_there(self):
        """A choice's action may return the scene to show next (Save... opens a Save dialog)."""
        with running_widgets(scene_class=_StageBelowTheDialog) as stage:
            save_dialog = SaveDialogScene(previous_scene=stage.scene)
            dialog, recording = _confirmation_dialog(
                stage.scene, _RecordingChoices(next_scenes={'Save...': save_dialog})
            )
            stage.open_scene(dialog)

            stage.type_key(pygame.K_RETURN)

            assert recording.chosen == ['Save...']
            # The scene manager went where the dialog's next_scene said, at the frame's end
            assert stage.manager.active_scene is save_dialog

    @pytest.mark.draws_frames
    def test_another_key_does_nothing(self, mocker):
        """A key the dialog does not use neither moves the focus nor chooses."""
        with _confirmation_dialog_on_the_stage() as (stage, dialog, recording):
            pressed = mocker.spy(dialog, 'on_key_down_event')

            stage.type_key(pygame.K_a, unicode='a')

            assert pressed.call_count == 1
            assert dialog.focused_choice == 0
            assert recording.chosen == []
            assert dialog.next_scene is None

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_ESCAPE, pygame.K_q])
    def test_no_key_release_quits_from_the_dialog(self, key, mocker):
        """Only a choice ends the dialog: releasing Esc or Q there posts no QUIT.

        Q is pressed in the dialog, which ignores the press; the scene manager notes it. Esc's
        press would cancel the dialog first, so its press is noted as the scene manager notes one
        the dialog was given (``record_key_press``), without its choice.
        """
        with _confirmation_dialog_on_the_stage() as (stage, dialog, recording):
            pygame.event.get(eventtype=pygame.QUIT)
            if key == pygame.K_q:
                stage.key_down(key)
                assert recording.chosen == []
            else:
                dialog.record_key_press(key=key)
            assert key in dialog._keys_pressed_in_scene
            released = mocker.spy(dialog, 'on_key_up_event')

            stage.key_up(key)

            assert released.call_count == 1
            assert pygame.event.get(eventtype=pygame.QUIT) == []
            assert stage.manager.quit_requested is False

    @pytest.mark.parametrize(
        ('buttons', 'chosen', 'focused'),
        [
            ([pygame.CONTROLLER_BUTTON_A], ['Save...'], 0),
            (
                [pygame.CONTROLLER_BUTTON_DPAD_RIGHT, pygame.CONTROLLER_BUTTON_A],
                ['Quit without saving'],
                1,
            ),
            ([pygame.CONTROLLER_BUTTON_DPAD_LEFT], [], 2),
            ([pygame.CONTROLLER_BUTTON_DPAD_RIGHT, pygame.CONTROLLER_BUTTON_B], ['Cancel'], 1),
            ([pygame.CONTROLLER_BUTTON_Y], [], 0),
        ],
    )
    @pytest.mark.draws_frames
    def test_a_controller_moves_with_the_d_pad_chooses_with_a_and_cancels_with_b(
        self, buttons, chosen, focused, mocker
    ):
        """D-pad Left and Right move the focus, A chooses, B cancels; other buttons do nothing.

        Each button is pressed and let go of on a stand-in pad, in one frame.
        """
        with _confirmation_dialog_on_the_stage(
            input_mode=InputMode.AUTO, stand_in_devices=(STAND_IN_PAD,)
        ) as (stage, dialog, recording):
            pressed_handler, _released_handler = pad_button_handlers(
                input_mode=InputMode.AUTO, pad=STAND_IN_PAD
            )
            pressed = mocker.spy(dialog, pressed_handler)

            for button in buttons:
                # Pressed and let go of in one frame, on the layer the handler above hears
                stage.run_frame(
                    *(
                        pad_button(
                            input_mode=InputMode.AUTO,
                            pad=STAND_IN_PAD,
                            button=button,
                            pressed=is_pressed,
                        )
                        for is_pressed in (True, False)
                    )
                )

            assert pressed.call_count == len(buttons)
            assert recording.chosen == chosen
            assert dialog.focused_choice == focused

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('index', [0, 1, 2])
    def test_clicking_a_button_chooses_it(self, index):
        """A left click released on a button chooses that button."""
        with _confirmation_dialog_on_the_stage() as (stage, dialog, recording):
            button_rect = dialog.panel.button_rects_on_screen()[index]

            # Its press first: a release whose press the dialog never saw goes nowhere
            stage.click(button_rect.center)

            assert recording.chosen == [['Save...', 'Quit without saving', 'Cancel'][index]]

    @pytest.mark.draws_frames
    def test_clicking_off_the_buttons_chooses_nothing(self, mocker):
        """A release on the panel between buttons, or off the panel, does nothing.

        Lone releases, as before: their presses were made before the dialog came up, so they stop
        at the scene (pointer capture) and never reach the panel. The panel's own choice between
        buttons is ``TestConfirmationDialogButtonsTakeOnlyTheirOwnClick``'s.
        """
        with _confirmation_dialog_on_the_stage() as (stage, dialog, recording):
            released = mocker.spy(dialog, 'on_left_mouse_button_up_event')

            stage.mouse_up(dialog.panel.rect.topleft)
            stage.mouse_up((0, 0))

            assert released.call_count == 2
            assert recording.chosen == []
            assert dialog.next_scene is None

    @pytest.mark.draws_frames
    def test_a_panel_with_no_one_to_tell_ignores_a_click(self, mocker):
        """A panel built without a callback takes a click on a button without error."""
        with _confirmation_dialog_on_the_stage() as (stage, dialog, _):
            dialog.panel.on_button_clicked = None
            center = dialog.panel.button_rects_on_screen()[0].center
            released = mocker.spy(dialog.panel, 'on_left_mouse_button_up_event')

            stage.click(center)

            assert released.call_count == 1
            assert dialog.next_scene is None

    def test_the_dialog_passes_a_quit_request_to_the_scene_below(self, previous_scene, mocker):
        """agrees_to_quit is the previous scene's answer, whatever it is."""
        dialog, _ = _confirmation_dialog(previous_scene)
        quit_event = HashableEvent(pygame.QUIT)

        assert dialog.agrees_to_quit(quit_event) is True
        mocker.patch.object(previous_scene, 'agrees_to_quit', return_value=False)
        assert dialog.agrees_to_quit(quit_event) is False

    def test_the_dialog_pauses_the_scene_below(self):
        """The scene below is paused, not cleaned up, and comes back without a new setup()."""
        assert ConfirmationDialogScene.PAUSES_PREVIOUS_SCENE is True

    @pytest.mark.parametrize(
        ('choice_count', 'default_choice', 'cancel_choice'),
        [(0, 0, 0), (2, 2, 0), (2, 0, 2), (2, -1, 0), (2, 0, -1)],
    )
    def test_a_dialog_without_choices_or_with_a_choice_out_of_range_is_refused(
        self, previous_scene, choice_count, default_choice, cancel_choice
    ):
        """No choices, or a default or cancel index outside them, raises ValueError."""
        recording = _RecordingChoices()
        with pytest.raises(ValueError, match='choice'):
            ConfirmationDialogScene(
                previous_scene=previous_scene,
                title='Quit?',
                message='',
                choices=[recording.choice(f'Choice {index}') for index in range(choice_count)],
                default_choice=default_choice,
                cancel_choice=cancel_choice,
            )

    def test_a_choice_is_frozen_and_takes_no_unknown_fields(self):
        """ConfirmationChoice is a frozen model that refuses unknown fields."""
        assert ConfirmationChoice.model_config.get('frozen') is True
        with pytest.raises(ValidationError):
            ConfirmationChoice.model_validate({
                'label': 'Cancel',
                'on_choose': lambda: None,
                'shortcut': 'c',
            })


# The stand-in game's background, which no dialog draws
GAME_BACKGROUND_COLOR = (0, 64, 0)


class _CountingScene(Scene):
    """A stand-in game that counts its setups and cleanups."""

    NAME = 'Counting'
    VERSION = '1.0'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.background_color = GAME_BACKGROUND_COLOR
        self.setups = 0
        self.cleanups = 0

    def setup(self):
        super().setup()
        self.setups += 1

    def cleanup(self):
        self.cleanups += 1
        super().cleanup()


class TestConfirmationDialogInTheFrameLoop:
    """The dialog in a running game: shown over the game, then back to it as it was."""

    @pytest.mark.draws_frames
    def test_cancel_returns_to_the_paused_game_without_setting_it_up_again(self):
        """The game is paused behind the dialog, not cleaned up, and resumes with no new setup."""
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game

        with golden_game(scene_class=_CountingScene, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _CountingScene)
            recording = _RecordingChoices()
            dialog = ConfirmationDialogScene(
                previous_scene=game,
                title='Quit?',
                message='Sure?',
                choices=[recording.choice('Quit'), recording.choice('Cancel')],
                cancel_choice=1,
            )
            game.next_scene = dialog
            panel_center = dialog.panel.rect.center
            for frame_keys in ([], [], [pygame.K_ESCAPE], [], []):
                for key in frame_keys:
                    post_input_event(
                        pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode='', scancode=0)
                    )
                manager.dt = FRAME_SECONDS
                manager.run_frame()

            assert manager.active_scene is game
            assert recording.chosen == ['Cancel']
            # The game's picture is back where the panel was drawn
            screen = required(pygame.display.get_surface(), what='the display')
            assert _rgb_at(screen, panel_center) == GAME_BACKGROUND_COLOR
            assert game.setups == 1
            assert game.cleanups == 0
            assert manager.quit_requested is False


# Every dialog scene shown over another, built over a scene, with how it is cancelled
DIALOG_KINDS_AND_THEIR_CANCEL = {
    'input': (
        lambda previous: InputConfirmationDialogScene(previous_scene=previous),
        lambda dialog: dialog.on_cancel_event(_mouse_up((0, 0)), None),
    ),
    'save': (
        lambda previous: SaveDialogScene(previous_scene=previous),
        lambda dialog: dialog.on_cancel_event(_mouse_up((0, 0)), None),
    ),
    'load': (
        lambda previous: LoadDialogScene(previous_scene=previous),
        lambda dialog: dialog.on_cancel_event(_mouse_up((0, 0)), None),
    ),
    'new canvas': (
        lambda previous: NewCanvasDialogScene(previous_scene=previous),
        lambda dialog: dialog.on_cancel_event(_mouse_up((0, 0)), None),
    ),
    'delete animation': (
        lambda previous: DeleteAnimationDialogScene(
            previous_scene=previous, animation_name='idle', on_confirm_callback=lambda: None
        ),
        lambda dialog: dialog.on_cancel_event(_mouse_up((0, 0))),
    ),
    'delete frame': (
        lambda previous: DeleteFrameDialogScene(
            previous_scene=previous,
            animation_name='idle',
            frame_index=0,
            on_confirm_callback=lambda: None,
        ),
        lambda dialog: dialog.on_cancel_event(_mouse_up((0, 0))),
    ),
    'confirmation': (
        lambda previous: ConfirmationDialogScene(
            previous_scene=previous,
            title='Sure?',
            message='',
            choices=[
                ConfirmationChoice(label='Yes', on_choose=lambda: None),
                ConfirmationChoice(label='No', on_choose=lambda: None),
            ],
            cancel_choice=1,
        ),
        lambda dialog: dialog.choose(index=dialog.cancel_choice),
    ),
}


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestADialogLeavesTheSceneBelowAsItWas:
    """Opening and cancelling any dialog leaves the scene below as it was (bugs/2026-12-07).

    A dialog that did not pause the scene below cleaned it up and ran its setup() again on the
    way back: Bitmappy's setup() reopens its --file, so the drawing was replaced.
    """

    @pytest.mark.parametrize('kind', DIALOG_KINDS_AND_THEIR_CANCEL)
    def test_every_dialog_scene_pauses_the_scene_below(self, kind, previous_scene):
        """Every dialog scene class in ui/dialogs.py pauses the scene it is shown over."""
        make_dialog, _ = DIALOG_KINDS_AND_THEIR_CANCEL[kind]

        assert make_dialog(previous_scene).PAUSES_PREVIOUS_SCENE is True

    def test_every_dialog_scene_class_is_in_the_table(self):
        """A new dialog scene class joins the table above, so the checks reach it."""
        import inspect

        import glitchygames.ui.dialogs as dialogs_module

        dialog_scene_classes = {
            name
            for name, value in inspect.getmembers(dialogs_module, inspect.isclass)
            if issubclass(value, Scene) and value.__module__ == dialogs_module.__name__
        }

        assert dialog_scene_classes == {
            'InputConfirmationDialogScene',
            'SaveDialogScene',
            'LoadDialogScene',
            'NewCanvasDialogScene',
            'DeleteAnimationDialogScene',
            'DeleteFrameDialogScene',
            'ConfirmationDialogScene',
        }

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', DIALOG_KINDS_AND_THEIR_CANCEL)
    def test_cancelling_returns_without_cleaning_up_or_setting_up_again(self, kind):
        """In a running game: open the dialog, cancel it; one setup, no cleanup, game shown."""
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game

        make_dialog, cancel = DIALOG_KINDS_AND_THEIR_CANCEL[kind]
        with golden_game(scene_class=_CountingScene, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _CountingScene)
            dialog = make_dialog(game)
            game.next_scene = dialog
            for _ in range(2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            assert manager.active_scene is dialog

            cancel(dialog)
            for _ in range(2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()

            assert manager.active_scene is game
            assert game.setups == 1
            assert game.cleanups == 0
            screen = required(pygame.display.get_surface(), what='the display')
            assert _rgb_at(screen, screen.get_rect().center) == GAME_BACKGROUND_COLOR


class _GameWithACanvas(_CountingScene):
    """The stand-in game with what the dialogs hand their text to, recording it all."""

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.canvas = _RecordingCanvas()
        self.outcomes = []

    def on_new_file_event(self, dimensions):
        self.outcomes.append(('new canvas', dimensions))

    def all_outcomes(self):
        """What the dialogs did to the game.

        Returns:
            list: (what, text) for each.
        """
        return [
            *self.outcomes,
            *(('load', path) for path in self.canvas.loaded_paths),
            *(('save', path) for path in self.canvas.saved_paths),
        ]


def _delete_animation_over(game):
    return DeleteAnimationDialogScene(
        previous_scene=game,
        animation_name='idle',
        on_confirm_callback=lambda: game.outcomes.append(('delete animation', 'confirmed')),
        on_cancel_callback=lambda: game.outcomes.append(('delete animation', 'canceled')),
    )


def _delete_frame_over(game):
    return DeleteFrameDialogScene(
        previous_scene=game,
        animation_name='idle',
        frame_index=0,
        on_confirm_callback=lambda: game.outcomes.append(('delete frame', 'confirmed')),
        on_cancel_callback=lambda: game.outcomes.append(('delete frame', 'canceled')),
    )


# Every dialog scene with an input box: how it is built, what is typed, and what the game is told
# when Return confirms and when Escape cancels
INPUT_DIALOGS_AND_THEIR_OUTCOMES = {
    'input': (lambda game: InputConfirmationDialogScene(previous_scene=game), 'ab', [], []),
    'save': (
        _save_dialog,
        'face.toml',
        [('save', 'face.toml')],
        [],
    ),
    'load': (
        _load_dialog,
        'face.toml',
        [('load', 'face.toml')],
        [],
    ),
    'new canvas': (
        _new_canvas_dialog,
        '8x8',
        [('new canvas', '8x8')],
        [],
    ),
    'delete animation': (
        _delete_animation_over,
        'idle',
        [('delete animation', 'confirmed')],
        [('delete animation', 'canceled')],
    ),
    'delete frame': (
        _delete_frame_over,
        'YES',
        [('delete frame', 'confirmed')],
        [('delete frame', 'canceled')],
    ),
}


def _post_key(event_type, *, key, unicode=''):
    """Post a key's press or release, as SDL delivers it."""
    post_input_event(pygame.event.Event(event_type, key=key, mod=0, unicode=unicode, scancode=0))


class TestReturnAndEscapeInARunningGame:
    """Real key events, through the real frame loop, confirm and cancel every input dialog."""

    def test_every_dialog_scene_with_an_input_box_is_in_the_table(self):
        """The table above has every dialog scene but the one that has no input box."""
        assert set(INPUT_DIALOGS_AND_THEIR_OUTCOMES) == (
            set(DIALOG_KINDS_AND_THEIR_CANCEL) - {'confirmation'}
        )

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_RETURN, pygame.K_ESCAPE], ids=['return', 'escape'])
    @pytest.mark.parametrize('kind', INPUT_DIALOGS_AND_THEIR_OUTCOMES)
    def test_the_key_ends_the_dialog_once(self, kind, key):
        """Type the text and press the key: one outcome, the dialog's focus gone, the game back."""
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game

        make_dialog, text, confirmed, canceled = INPUT_DIALOGS_AND_THEIR_OUTCOMES[kind]
        with golden_game(scene_class=_GameWithACanvas, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _GameWithACanvas)

            def run_two_frames():
                for _ in range(2):
                    manager.dt = FRAME_SECONDS
                    manager.run_frame()

            dialog = make_dialog(game)
            game.next_scene = dialog
            run_two_frames()
            assert manager.active_scene is dialog
            for character in text:
                _post_key(pygame.KEYDOWN, key=ord(character.lower()), unicode=character)
                _post_key(pygame.KEYUP, key=ord(character.lower()))
            run_two_frames()
            assert dialog.dialog.input_box.text == text
            assert game.all_outcomes() == []

            # The release comes frames after the press, to the game the dialog handed back to
            _post_key(pygame.KEYDOWN, key=key)
            run_two_frames()
            _post_key(pygame.KEYUP, key=key)
            run_two_frames()

            assert manager.active_scene is game
            assert game.all_outcomes() == (confirmed if key == pygame.K_RETURN else canceled)
            assert held_input_focus_names() == []
            assert manager.quit_requested is False


class TestSubmittingADialogsBoxInARunningGame:
    """A submit of the dialog's own box, wired as the dialog wired it, confirms the dialog."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', INPUT_DIALOGS_AND_THEIR_OUTCOMES)
    def test_a_submit_confirms_the_dialog_once(self, kind, mocker):
        """One confirm, with the box as event and trigger; one outcome; the game is back."""
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game

        make_dialog, text, confirmed, _ = INPUT_DIALOGS_AND_THEIR_OUTCOMES[kind]
        with golden_game(scene_class=_GameWithACanvas, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _GameWithACanvas)

            def run_two_frames():
                for _ in range(2):
                    manager.dt = FRAME_SECONDS
                    manager.run_frame()

            scene = make_dialog(game)
            game.next_scene = scene
            run_two_frames()
            assert manager.active_scene is scene
            input_box = scene.dialog.input_box
            input_box.text = text
            confirm = mocker.spy(scene, 'on_confirm_event')
            cancel = mocker.spy(scene, 'on_cancel_event')

            input_box.on_input_box_submit_event(_key_down(pygame.K_RETURN, unicode='\r'))
            run_two_frames()

            confirm.assert_called_once_with(event=input_box, trigger=input_box)
            cancel.assert_not_called()
            assert game.all_outcomes() == confirmed
            assert manager.active_scene is game
            assert held_input_focus_names() == []


class TestInputDialogScenesAreFreed:
    """The box's callbacks are its dialog's methods: a cycle, which keeps nothing alive."""

    @pytest.mark.parametrize('kind', INPUT_DIALOGS_AND_THEIR_OUTCOMES)
    def test_a_dialog_scene_no_one_holds_is_collected(self, kind, previous_scene):
        """Once used and let go of, the scene, its dialog and its box are all freed."""
        make_dialog, *_ = INPUT_DIALOGS_AND_THEIR_OUTCOMES[kind]
        scene = make_dialog(previous_scene)
        scene.setup()
        scene.cleanup()
        references = [
            weakref.ref(scene),
            weakref.ref(scene.dialog),
            weakref.ref(scene.dialog.input_box),
        ]

        del scene
        gc.collect()

        assert [reference() for reference in references] == [None, None, None]


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDialogScenesPassQuitRequestsOn:
    """Every dialog scene shown over another passes a quit request to the scene below."""

    @pytest.mark.parametrize(
        'make_dialog',
        [
            lambda previous: InputConfirmationDialogScene(previous_scene=previous),
            lambda previous: SaveDialogScene(previous_scene=previous),
            lambda previous: LoadDialogScene(previous_scene=previous),
            lambda previous: NewCanvasDialogScene(previous_scene=previous),
            lambda previous: DeleteAnimationDialogScene(
                previous_scene=previous, animation_name='idle', on_confirm_callback=lambda: None
            ),
            lambda previous: DeleteFrameDialogScene(
                previous_scene=previous,
                animation_name='idle',
                frame_index=0,
                on_confirm_callback=lambda: None,
            ),
        ],
    )
    def test_the_answer_is_the_previous_scenes(self, previous_scene, mocker, make_dialog):
        """Yes while the scene below says yes; no once it says no."""
        dialog = make_dialog(previous_scene)
        quit_event = HashableEvent(pygame.QUIT)

        assert dialog.agrees_to_quit(quit_event) is True
        mocker.patch.object(previous_scene, 'agrees_to_quit', return_value=False)
        assert dialog.agrees_to_quit(quit_event) is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestSaveDialogOnSaved:
    """SaveDialogScene's on_saved runs after a save that worked, and only then."""

    def test_on_saved_runs_once_after_a_save_that_worked(self, previous_scene):
        """The canvas saved: on_saved runs, after the save."""
        saved_when_called = []
        dialog = _save_dialog(
            previous_scene,
            on_saved=lambda: saved_when_called.append(list(previous_scene.canvas.saved_paths)),
        )
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert saved_when_called == [['output.toml']]

    def test_on_saved_does_not_run_when_the_save_failed(self, previous_scene):
        """The canvas raised: the error is shown and on_saved never runs."""
        calls = []
        previous_scene.debug_text = _RecordingDebugText()
        previous_scene.canvas.save_error = OSError('disk full')
        dialog = _save_dialog(
            previous_scene,
            on_error=_show_in_debug_text(previous_scene),
            on_saved=lambda: calls.append(1),
        )
        dialog.dialog.input_box.text = 'output.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert calls == []
        assert 'disk full' in previous_scene.debug_text.text

    def test_on_saved_does_not_run_for_a_refused_name(self, previous_scene, mocker):
        """A name the platform refuses saves nothing, so on_saved never runs."""
        calls = []
        previous_scene.debug_text = _RecordingDebugText()
        mocker.patch('glitchygames.ui.dialogs._file_name_problem', return_value='refused')
        dialog = SaveDialogScene(previous_scene=previous_scene, on_saved=lambda: calls.append(1))
        dialog.dialog.input_box.text = 'a:b.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert calls == []


# ============================================================================
# From test_input_dialog_coverage.py
# ============================================================================


def _create_input_dialog(parent=None, groups=None):
    """Create an InputDialog with standard test configuration.

    Args:
        parent: The dialog's parent, or None.
        groups: The sprite group to make it in (``stage.groups`` on the stage), or None for one
            of its own.

    Returns:
        An InputDialog instance configured for testing.
    """
    return InputDialog(
        x=TEST_INPUT_DIALOG_X,
        y=TEST_INPUT_DIALOG_Y,
        width=TEST_INPUT_DIALOG_WIDTH,
        height=TEST_INPUT_DIALOG_HEIGHT,
        name='test_input_dialog',
        dialog_text='Enter a value:',
        confirm_text='OK',
        cancel_text='Cancel',
        parent=parent,
        groups=pygame.sprite.LayeredDirty() if groups is None else groups,
    )


def _dialog_scene_with_input_dialog(previous_scene):
    """Create a real dialog scene and an InputDialog whose parent is that scene.

    Returns:
        tuple: (the scene, the InputDialog).
    """
    scene = InputConfirmationDialogScene(
        previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
    )
    return scene, _create_input_dialog(parent=scene)


def _local_center(dialog, component):
    """Return a component's centre in the dialog image's coordinates.

    Returns:
        tuple: The (x, y) point.
    """
    return (component.rect.centerx - dialog.rect.x, component.rect.centery - dialog.rect.y)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogUpdate:
    """Test InputDialog.update() rendering, on its real image."""

    def test_update_fills_background(self):
        """Test that update fills the image with black background."""
        dialog = _create_input_dialog()
        assert dialog.image is not None
        dialog.image.fill(MARKER_COLOR)

        dialog.update()

        # Inside the border, above the dialog text (which starts 20 px down)
        assert _rgb_at(dialog.image, (5, 5)) == INPUT_DIALOG_BACKGROUND_COLOR
        assert _rgb_at(dialog.image, (TEST_INPUT_DIALOG_WIDTH - 5, 5)) == (
            INPUT_DIALOG_BACKGROUND_COLOR
        )

    def test_update_draws_border(self):
        """Test that update draws a 1-pixel gray border rectangle."""
        dialog = _create_input_dialog()
        assert dialog.image is not None
        dialog.image.fill(MARKER_COLOR)

        dialog.update()

        last_x = TEST_INPUT_DIALOG_WIDTH - 1
        last_y = TEST_INPUT_DIALOG_HEIGHT - 1
        for corner in [(0, 0), (last_x, 0), (0, last_y), (last_x, last_y)]:
            assert _rgb_at(dialog.image, corner) == INPUT_DIALOG_BORDER_COLOR
        assert _rgb_at(dialog.image, (1, 1)) == INPUT_DIALOG_BACKGROUND_COLOR

    def test_update_blits_all_components(self):
        """Test that update draws every nested component at its place in the dialog."""
        dialog = _create_input_dialog()
        assert dialog.image is not None
        component_colors = {
            'dialog_text_sprite': (200, 10, 10),
            'cancel_button': (10, 200, 10),
            'confirm_button': (10, 10, 200),
            'input_box': (200, 200, 10),
        }
        for component_name, color in component_colors.items():
            getattr(dialog, component_name).image.fill(color)

        dialog.update()

        for component_name, color in component_colors.items():
            component = getattr(dialog, component_name)
            assert _rgb_at(dialog.image, _local_center(dialog, component)) == color, component_name

    def test_update_marks_components_dirty(self):
        """Test that update sets dirty=1 on nested components."""
        dialog = _create_input_dialog()
        dialog.dialog_text_sprite.dirty = 0
        dialog.cancel_button.dirty = 0
        dialog.confirm_button.dirty = 0

        dialog.update()

        assert dialog.dialog_text_sprite.dirty == 1
        assert dialog.cancel_button.dirty == 1
        assert dialog.confirm_button.dirty == 1


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogConfirmEvent:
    """Test InputDialog.on_confirm_event()."""

    def test_confirm_event_delegates_to_parent(self, previous_scene):
        """The confirm reaches the parent dialog scene, which returns to the previous scene."""
        scene, dialog = _dialog_scene_with_input_dialog(previous_scene)

        dialog.on_confirm_event(event=_mouse_up((0, 0)), trigger=dialog.confirm_button)

        assert scene.next_scene is previous_scene
        # The scene owns another dialog; this one is the test's own, so the test lets go of it
        dialog.input_box.deactivate()

    def test_confirm_event_without_parent(self, caplog):
        """With no parent, a confirm is only logged."""
        dialog = _create_input_dialog(parent=None)

        with caplog.at_level(logging.INFO, logger='game.ui'):
            dialog.on_confirm_event(event=_mouse_up((0, 0)), trigger=dialog.confirm_button)

        assert 'test_input_dialog: Got confirm event!' in caplog.text


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogCancelEvent:
    """Test InputDialog.on_cancel_event()."""

    def test_cancel_event_delegates_to_parent(self, previous_scene):
        """The cancel reaches the parent dialog scene, which returns to the previous scene."""
        scene, dialog = _dialog_scene_with_input_dialog(previous_scene)

        dialog.on_cancel_event(event=_mouse_up((0, 0)), trigger=dialog.cancel_button)

        assert scene.next_scene is previous_scene
        # The scene owns another dialog; this one is the test's own, so the test lets go of it
        dialog.input_box.deactivate()

    def test_cancel_event_without_parent(self, caplog):
        """With no parent, a cancel is only logged."""
        dialog = _create_input_dialog(parent=None)

        with caplog.at_level(logging.INFO, logger='game.ui'):
            dialog.on_cancel_event(event=_mouse_up((0, 0)), trigger=dialog.cancel_button)

        assert 'test_input_dialog: Got cancel event!' in caplog.text


class TestInputDialogInputBoxSubmitEvent:
    """Test InputDialog.on_input_box_submit_event()."""

    def test_input_box_submit_calls_confirm_event(self, previous_scene):
        """A submit from the input box confirms: a load dialog hands its text to the canvas."""
        scene = _load_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        input_box = scene.dialog.input_box
        input_box.name = 'test_input'
        input_box.text = 'hello world'

        scene.dialog.on_input_box_submit_event(control=input_box)

        assert previous_scene.canvas.loaded_paths == ['hello world']
        assert scene.next_scene is previous_scene


class TestInputDialogInputBoxCancelEvent:
    """Test InputDialog.on_input_box_cancel_event()."""

    def test_input_box_cancel_calls_cancel_event(self, previous_scene):
        """A cancel from the input box cancels: nothing is loaded, the dialog is dismissed."""
        scene = _load_dialog(previous_scene, groups=pygame.sprite.LayeredDirty())
        input_box = scene.dialog.input_box
        input_box.name = 'test_input'
        input_box.text = 'hello world'

        scene.dialog.on_input_box_cancel_event(control=input_box)

        assert previous_scene.canvas.loaded_paths == []
        assert scene.next_scene is previous_scene


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogMouseButtonUpEvent:
    """Test InputDialog.on_mouse_button_up_event()."""

    @pytest.mark.draws_frames
    def test_click_within_input_box_activates(self, mocker):
        """A click on the input box activates it: the dialog's release, under the box."""
        with running_widgets() as stage:
            dialog = stage.place(_create_input_dialog(groups=stage.groups))
            dialog.input_box.deactivate()
            # Who activates the box: the qualified name of each caller of its activate()
            activated_by = []
            activate = dialog.input_box.activate

            def watched_activate():
                activated_by.append(inspect.stack(context=0)[1].frame.f_code.co_qualname)
                activate()

            mocker.patch.object(dialog.input_box, 'activate', new=watched_activate)

            # Position within the input box rect
            stage.mouse_down(dialog.input_box.rect.center)
            assert dialog.input_box.is_active is False
            stage.mouse_up(dialog.input_box.rect.center)

            # The dialog's own handler activates the box. The box may also activate itself on a
            # left release over it, outside the dialog's handler, which is not counted here
            # (bugs/2026-12-18-a-bare-input-box-takes-no-click-and-no-key-release.md)
            assert activated_by.count('InputDialog.on_mouse_button_up_event') == 1
            assert dialog.input_box.is_active is True

    @pytest.mark.draws_frames
    def test_click_outside_input_box_deactivates(self, mocker):
        """A release outside the input box deactivates it.

        Pressed on the box (which keeps it active: a press off it would take its focus
        first) and let go of far outside it, at (0, 0): the release goes to the sprites the press
        did (pointer capture), the dialog among them.
        """
        with running_widgets() as stage:
            dialog = stage.place(_create_input_dialog(groups=stage.groups))
            dialog.input_box.activate()
            released = mocker.spy(dialog, 'on_mouse_button_up_event')
            stage.mouse_down(dialog.input_box.rect.center)
            assert dialog.input_box.is_active is True

            # Position far outside the input box
            stage.mouse_up((0, 0))

            assert released.call_count == 1
            assert dialog.input_box.is_active is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogKeyUpEvent:
    """Test InputDialog.on_key_up_event()."""

    @pytest.mark.draws_frames
    def test_key_up_routes_to_active_input_box(self, mocker):
        """A key-up reaches the active input box (Escape's release deactivates it).

        The dialog is a running dialog scene's, which hands it the release: a lone one, as
        Escape's press would cancel the dialog.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            dialog = scene.dialog
            released = mocker.spy(dialog, 'on_key_up_event')
            assert dialog.input_box.is_active is True

            stage.key_up(pygame.K_ESCAPE)

            assert released.call_count == 1
            assert dialog.input_box.is_active is False

    def test_key_up_tab_activates_input_box(self):
        """Test Tab key activates the input box when it is inactive.

        Kept as a call of the handler: a dialog scene hands its dialog a key only while the box
        is active (its own ``on_key_up_event`` activates the box on Tab), and a scene hands keys
        only to a focused sprite, so no frame gives the dialog a key with its box inactive.
        """
        dialog = _create_input_dialog()
        dialog.input_box.is_active = False

        dialog.on_key_up_event(_key_up(pygame.K_TAB))

        assert dialog.input_box.is_active is True

    def test_key_up_non_tab_when_inactive_calls_super(self):
        """A non-Tab key-up with the input box inactive changes nothing.

        Kept as a call of the handler, as ``test_key_up_tab_activates_input_box`` says.
        """
        dialog = _create_input_dialog()
        dialog.input_box.is_active = False

        dialog.on_key_up_event(_key_up(pygame.K_ESCAPE))

        assert dialog.input_box.is_active is False
        assert not dialog.input_box.text


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogKeyDownEvent:
    """Test InputDialog.on_key_down_event()."""

    def test_key_down_tab_activates_input_box(self):
        """Test Tab key activates the input box (and types no tab).

        Kept as a call of the handler: a dialog scene hands its dialog a key press only while
        the box is active, and a scene hands keys only to a focused sprite, so no frame gives
        the dialog a key with its box inactive.
        """
        dialog = _create_input_dialog()
        dialog.input_box.is_active = False

        dialog.on_key_down_event(_key_down(pygame.K_TAB, unicode='\t'))

        assert dialog.input_box.is_active is True
        assert not dialog.input_box.text

    @pytest.mark.draws_frames
    def test_tab_pressed_in_the_box_types_no_tab(self, mocker):
        """Tab pressed with the box active reaches the dialog's Tab branch, and types no tab.

        The box keeps the focus: the deliverable half of the kept test above.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            dialog = scene.dialog
            pressed = mocker.spy(dialog, 'on_key_down_event')
            typed = mocker.spy(dialog.input_box, 'on_key_down_event')

            # Pressed only: Tab's release takes the focus from the box (InputBox.on_key_up_event)
            stage.run_frame(key_event(event_type=pygame.KEYDOWN, key=pygame.K_TAB, unicode='\t'))

            assert pressed.call_count == 1
            assert typed.call_count == 0
            assert dialog.input_box.is_active is True
            assert not dialog.input_box.text

    @pytest.mark.draws_frames
    def test_key_down_routes_to_input_box(self, mocker):
        """A non-Tab key-down types into the input box, which redraws its text.

        The dialog is a running dialog scene's, which hands it the key.
        """
        with _dialog_on_the_stage(_input_confirmation_dialog) as (stage, scene):
            dialog = scene.dialog
            empty_text_width = dialog.input_box.text_image.get_width()
            pressed = mocker.spy(dialog, 'on_key_down_event')

            stage.type_key(pygame.K_a, unicode='a')

            assert pressed.call_count == 1
            assert dialog.input_box.text == 'a'
            assert dialog.input_box.text_image.get_width() > empty_text_width


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogUpdateNestedSprites:
    """Test InputDialog.update_nested_sprites()."""

    def test_update_nested_sprites_syncs_dirty(self):
        """Test update_nested_sprites syncs dirty flag to buttons."""
        dialog = _create_input_dialog()
        dialog.dirty = 2

        dialog.update_nested_sprites()

        assert dialog.cancel_button.dirty == 2
        assert dialog.confirm_button.dirty == 2


# ============================================================================
# The game's key repeat and text input are what they were after a dialog hands back
# ============================================================================


@pytest.fixture(params=[QUIET_GAME, BUSY_GAME], ids=['quiet-game', 'busy-game'])
def game_input(request, mocker):
    """The process in the state a game had before a dialog opened: repeat off, or its own.

    Yields:
        GameInputWatch: The watch on key repeat and text input.
    """
    yield from watch_game_input(mocker=mocker, scenario=request.param)


@pytest.fixture(params=[QUIET_GAME, BUSY_GAME], ids=['quiet-game', 'busy-game'])
def game_input_scenario(request):
    """What a game set before a dialog opened over it: repeat off, or its own.

    Returns:
        GameInputScenario: The settings.
    """
    return request.param


@contextlib.contextmanager
def _dialog_over_a_game_with_its_input_settings(make_dialog, *, mocker, scenario):
    """Run the stage as a game with its own key repeat and text input, then open the dialog.

    The game sets them once it runs, as a game's setup does: the engine's start turns text
    input on, so settings made before it would not be the game's.

    Yields:
        tuple: The running stage, the dialog and the watch on the game's input settings.
    """
    with (
        running_widgets(scene_class=_StageBelowTheDialog) as stage,
        contextlib.contextmanager(watch_game_input)(mocker=mocker, scenario=scenario) as watch,
    ):
        dialog = make_dialog(stage.scene)
        stage.open_scene(dialog)
        # The dialog took the keys: its box holds the input focus, so a hand-back has something
        # to give back
        assert dialog.dialog.input_box.is_active is True
        assert len(held_input_focus_names()) == 1
        yield stage, dialog, watch


def _delete_animation_dialog(previous_scene):
    return DeleteAnimationDialogScene(
        previous_scene=previous_scene,
        animation_name='idle',
        on_confirm_callback=lambda: None,
        groups=pygame.sprite.LayeredDirty(),
    )


def _delete_frame_dialog(previous_scene):
    return _create_delete_frame_dialog(previous_scene, confirm_callback=lambda: None)


@pytest.mark.parametrize(
    ('make_dialog', 'confirming_text'),
    [(_delete_animation_dialog, 'idle'), (_delete_frame_dialog, 'YES')],
    ids=['delete-animation', 'delete-frame'],
)
class TestDeleteDialogsHandBackTheGamesInputSettings:
    """After a delete dialog closes, key repeat and text input are what the game had."""

    @pytest.mark.draws_frames
    def test_cancel_after_a_key_was_let_go(
        self, mocker, game_input_scenario, make_dialog, confirming_text
    ):
        """A lone release (its press made before the dialog came up), then Cancel."""
        with _dialog_over_a_game_with_its_input_settings(
            make_dialog, mocker=mocker, scenario=game_input_scenario
        ) as (stage, dialog, game_input):
            released = mocker.spy(dialog, 'on_key_up_event')
            stage.key_up(pygame.K_a)
            assert released.call_count == 1

            dialog.on_cancel_event(event=None)

            assert stage.manager.active_scene is stage.scene
            assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.draws_frames
    def test_confirm_after_a_key_was_let_go(
        self, mocker, game_input_scenario, make_dialog, confirming_text
    ):
        """The confirming text typed, each key pressed and let go of, then Confirm."""
        with _dialog_over_a_game_with_its_input_settings(
            make_dialog, mocker=mocker, scenario=game_input_scenario
        ) as (stage, dialog, game_input):
            stage.type_text(confirming_text)
            assert dialog.dialog.input_box.text == confirming_text

            dialog.on_confirm_event(event=None)

            assert stage.manager.active_scene is stage.scene
            assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.draws_frames
    def test_escape_in_the_box_cancels(
        self, mocker, game_input_scenario, make_dialog, confirming_text
    ):
        """Escape pressed in the box cancels; its release goes to the game handed back to."""
        with _dialog_over_a_game_with_its_input_settings(
            make_dialog, mocker=mocker, scenario=game_input_scenario
        ) as (stage, _, game_input):
            stage.type_key(pygame.K_ESCAPE)

            assert stage.manager.active_scene is stage.scene
            assert game_input.current_scenario() == game_input.scenario


def _dialog_scenes_over(previous_scene):
    """Build one of each scene that holds an InputDialog, without setting any up.

    Returns:
        list: The input, delete animation and delete frame dialog scenes.
    """
    return [
        InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        ),
        DeleteAnimationDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            on_confirm_callback=lambda: None,
            on_cancel_callback=lambda: None,
            groups=pygame.sprite.LayeredDirty(),
        ),
        DeleteFrameDialogScene(
            previous_scene=previous_scene,
            animation_name='idle',
            frame_index=0,
            on_confirm_callback=lambda: None,
            on_cancel_callback=lambda: None,
            groups=pygame.sprite.LayeredDirty(),
        ),
    ]


class TestTheFocusComesWhenTheSceneSetsUpNotWhenItIsBuilt:
    """A scene asked for (``next_scene = Dialog(...)``) is built while the game still runs.

    Its box takes SDL's key repeat and text input when the scene becomes active (``setup()``), so
    a dialog built and never shown, or whose ``__init__`` fails, holds nothing
    (bugs/2026-12-13-input-box-leaves-key-repeat-on.md).
    """

    def test_building_a_dialog_scene_holds_nothing(self, previous_scene, game_input):
        scenes = _dialog_scenes_over(previous_scene)

        assert held_input_focus_names() == []
        assert game_input.current_scenario() == game_input.scenario
        assert len(scenes) == 3

    def test_building_an_input_dialog_holds_nothing(self, previous_scene, game_input):
        scene = InputConfirmationDialogScene(
            previous_scene=previous_scene, groups=pygame.sprite.LayeredDirty()
        )

        assert scene.dialog.input_box.is_active is False
        assert held_input_focus_names() == []

    def test_setting_up_gives_the_box_the_focus_and_cleanup_gives_it_back(
        self, previous_scene, game_input
    ):
        for scene in _dialog_scenes_over(previous_scene):
            scene.setup()

            assert scene.dialog.input_box.is_active is True
            assert len(held_input_focus_names()) == 1

            scene.cleanup()

            assert held_input_focus_names() == []
            assert game_input.current_scenario() == game_input.scenario


# The dialogs that hand a confirmed value on: how each is built over a scene with its callback (or
# None), and what is typed
VALUE_DIALOGS = {
    'new canvas': (
        lambda game, callback: NewCanvasDialogScene(previous_scene=game, on_new_canvas=callback),
        '8x8',
    ),
    'load': (
        lambda game, callback: LoadDialogScene(previous_scene=game, on_load=callback),
        'face.toml',
    ),
    'save': (
        lambda game, callback: SaveDialogScene(previous_scene=game, on_save=callback),
        'face.toml',
    ),
}


class TestConfirmingOverAPlainScene:
    """Over a scene that adds nothing, a click on the confirm button closes the dialog.

    bugs/2026-12-15-file-dialogs-raise-over-a-scene-without-a-canvas.md.
    """

    @staticmethod
    def _click_confirm(*, manager, dialog, text):
        """Show the dialog over the running game, type the text and click its confirm button."""
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS

        def run_two_frames():
            for _ in range(2):
                manager.dt = FRAME_SECONDS
                manager.run_frame()

        manager.active_scene.next_scene = dialog
        run_two_frames()
        assert manager.active_scene is dialog
        dialog.dialog.input_box.text = text
        position = dialog.dialog.confirm_button.rect.center
        for event_type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            post_input_event(pygame.event.Event(event_type, pos=position, button=1))
            run_two_frames()

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', VALUE_DIALOGS)
    def test_without_a_callback_a_confirm_only_closes_the_dialog(self, kind, tmp_path, monkeypatch):
        """Nobody asked for the value: the game is back, and no file was written."""
        from glitchygames.replay.tools.golden_traces import golden_game

        monkeypatch.chdir(tmp_path)
        make_dialog, text = VALUE_DIALOGS[kind]
        with golden_game(scene_class=_CountingScene, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _CountingScene)

            self._click_confirm(manager=manager, dialog=make_dialog(game, None), text=text)

            assert manager.active_scene is game
            assert (game.setups, game.cleanups) == (1, 0)
            assert held_input_focus_names() == []
            assert list(tmp_path.iterdir()) == []

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', VALUE_DIALOGS)
    def test_the_callback_gets_the_confirmed_value_once(self, kind):
        """The owner's callback is told what was typed, and the game is back."""
        from glitchygames.replay.tools.golden_traces import golden_game

        make_dialog, text = VALUE_DIALOGS[kind]
        confirmed_values = []
        with golden_game(scene_class=_CountingScene, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _CountingScene)
            dialog = make_dialog(game, confirmed_values.append)

            self._click_confirm(manager=manager, dialog=dialog, text=text)

            assert confirmed_values == [text]
            assert manager.active_scene is game

    @pytest.mark.parametrize('kind', VALUE_DIALOGS)
    def test_the_callback_runs_before_the_dialog_closes(self, kind):
        """As it runs, the dialog still holds its sprites and has not asked to go back."""
        make_dialog, text = VALUE_DIALOGS[kind]
        game = _CountingScene()
        open_when_called = []

        def look_at_the_dialog(_value):
            open_when_called.append((dialog.next_scene, dialog.dialog in dialog.all_sprites))

        dialog = make_dialog(game, look_at_the_dialog)
        dialog.dialog.input_box.text = text

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert open_when_called == [(None, True)]
        assert dialog.next_scene is game

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('kind', VALUE_DIALOGS)
    def test_a_callback_can_go_to_another_scene_through_the_previous_one(self, kind):
        """The previous scene's ``next_scene`` is followed, the dialog's own is not."""
        from glitchygames.replay.tools.golden_traces import golden_game

        make_dialog, text = VALUE_DIALOGS[kind]
        with golden_game(scene_class=_CountingScene, random_seed=1) as manager:
            game = manager.active_scene
            assert isinstance(game, _CountingScene)
            next_level = _CountingScene(options=game.options)

            def go_to_the_next_level(_value):
                game.next_scene = next_level

            dialog = make_dialog(game, go_to_the_next_level)

            self._click_confirm(manager=manager, dialog=dialog, text=text)

            assert manager.active_scene is next_level


class TestSaveDialogCallbacks:
    """What the Save dialog tells its owner, over a scene that adds nothing."""

    def test_without_on_save_nothing_is_reported_as_saved_or_handed_over(self):
        """No file was written, so there is nothing to note as saved and nothing to download."""
        user_files = _RecordingUserFiles()
        install_user_files(user_files=user_files)
        saved_notices = []
        game = _CountingScene()
        dialog = SaveDialogScene(previous_scene=game, on_saved=lambda: saved_notices.append(True))
        dialog.dialog.input_box.text = 'face.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert saved_notices == []
        assert user_files.saved_files == []
        assert dialog.next_scene is game

    def test_a_refused_name_reaches_no_callback_but_on_error(self, mocker):
        """The platform refuses the name: nothing is saved, and the dialog stays open."""
        mocker.patch('glitchygames.ui.dialogs._file_name_problem', return_value='refused')
        calls = []
        dialog = SaveDialogScene(
            previous_scene=_CountingScene(),
            on_save=lambda path: calls.append(('save', path)),
            on_saved=lambda: calls.append(('saved', '')),
            on_error=lambda message: calls.append(('error', message)),
        )
        dialog.dialog.input_box.text = 'a:b.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert calls == [('error', 'refused')]
        assert dialog.next_scene is None

    @pytest.mark.parametrize('save_error', [OSError('disk full'), ValueError('bad'), KeyError('k')])
    def test_a_failed_save_is_not_handed_to_the_player(self, save_error):
        """Whatever the save raised, the browser is given no file and the dialog closes."""

        def refuse_to_save(_path):
            raise save_error

        user_files = _RecordingUserFiles()
        install_user_files(user_files=user_files)
        messages = []
        game = _CountingScene()
        dialog = SaveDialogScene(
            previous_scene=game, on_save=refuse_to_save, on_error=messages.append
        )
        dialog.dialog.input_box.text = 'face.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert user_files.saved_files == []
        assert len(messages) == 1
        assert dialog.next_scene is game

    @pytest.mark.parametrize(
        'has_on_error',
        [
            pytest.param(True, id='on_error'),
            pytest.param(
                False,
                marks=pytest.mark.expected_log(
                    'ERROR', 'game.ui.dialogs', 'Error saving face.toml: no room for face.toml'
                ),
                id='no on_error',
            ),
        ],
    )
    def test_a_failed_save_is_told_to_on_error(self, has_on_error):
        """The save raised: on_error gets the message; without one it is logged as an error.

        The dialog closes either way.
        """

        def refuse_to_save(path):
            message = f'no room for {path}'
            raise OSError(message)

        messages = []
        game = _CountingScene()
        dialog = SaveDialogScene(
            previous_scene=game,
            on_save=refuse_to_save,
            on_error=messages.append if has_on_error else None,
        )
        dialog.dialog.input_box.text = 'face.toml'

        dialog.on_confirm_event(_mouse_up((0, 0)), dialog.dialog.confirm_button)

        assert messages == (
            ['Error saving face.toml: no room for face.toml'] if has_on_error else []
        )
        assert dialog.next_scene is game


# ============================================================================
# ConfirmationDialogScene: a button acts only on a click that began and ended on it
# (see the bug record of 2026-12-17: a confirmation dialog chooses the button under any release)
# ============================================================================


class _GameBehindTheDialog(Scene):
    """A plain game, with no sprites, that a confirmation dialog is shown over."""

    NAME = 'GameBehindTheDialog'


def _post_mouse(manager, event_type, position, *, button=1):
    """Post one mouse event as input and run the frame that takes it."""
    post_input_event(pygame.event.Event(event_type, {'pos': position, 'button': button}))
    manager.run_frame()


def _click(manager, *, pressed_at, released_at, button=1):
    """Press a button at one place and let go of it at another, each in a frame of its own."""
    _post_mouse(manager, pygame.MOUSEBUTTONDOWN, pressed_at, button=button)
    _post_mouse(manager, pygame.MOUSEBUTTONUP, released_at, button=button)


def _open_the_dialog_over_a_game(manager, recording=None):
    """Show a Save..., Quit, Cancel dialog over the running game, in real frames.

    Returns:
        tuple: The dialog and the recording choices.
    """
    game = manager.active_scene
    dialog, recording = _confirmation_dialog(game, recording)
    game.next_scene = dialog
    manager.run_frame()
    assert manager.active_scene is dialog
    return dialog, recording


@pytest.mark.draws_frames
class TestConfirmationDialogButtonsTakeOnlyTheirOwnClick:
    """A button acts when its own press and release both land on it (pointer capture)."""

    @pytest.mark.parametrize('index', [0, 1, 2])
    def test_a_click_pressed_and_released_on_a_button_chooses_it_once(self, index):
        """The one gesture that chooses: press and release on the same button."""
        with golden_game(scene_class=_GameBehindTheDialog, random_seed=1) as manager:
            dialog, recording = _open_the_dialog_over_a_game(manager)
            center = dialog.panel.button_rects_on_screen()[index].center

            _click(manager, pressed_at=center, released_at=center)

            assert recording.chosen == [['Save...', 'Quit without saving', 'Cancel'][index]]

    @pytest.mark.parametrize(
        'pressed_on', ['the scene behind', 'the panel between buttons', 'another button']
    )
    def test_a_press_elsewhere_let_go_over_a_button_chooses_nothing(self, pressed_on):
        """Pressed in the scene behind (or on the panel, or on another button), let go over Quit."""
        with golden_game(scene_class=_GameBehindTheDialog, random_seed=1) as manager:
            dialog, recording = _open_the_dialog_over_a_game(manager)
            rects = dialog.panel.button_rects_on_screen()
            pressed_at = {
                'the scene behind': (5, 5),
                'the panel between buttons': dialog.panel.rect.topleft,
                'another button': rects[0].center,
            }[pressed_on]

            _click(manager, pressed_at=pressed_at, released_at=rects[1].center)

            assert recording.chosen == []
            assert dialog.next_scene is None

    def test_a_press_on_a_button_let_go_elsewhere_chooses_nothing(self):
        """Pressed on Quit, dragged off and let go in the scene behind: no choice."""
        with golden_game(scene_class=_GameBehindTheDialog, random_seed=1) as manager:
            dialog, recording = _open_the_dialog_over_a_game(manager)
            center = dialog.panel.button_rects_on_screen()[1].center

            _click(manager, pressed_at=center, released_at=(5, 5))

            assert recording.chosen == []
            assert dialog.next_scene is None

    def test_a_release_whose_press_the_dialog_never_saw_chooses_nothing(self):
        """A lone release over a button (its press was before the dialog came up) goes nowhere."""
        with golden_game(scene_class=_GameBehindTheDialog, random_seed=1) as manager:
            dialog, recording = _open_the_dialog_over_a_game(manager)

            _post_mouse(
                manager, pygame.MOUSEBUTTONUP, dialog.panel.button_rects_on_screen()[0].center
            )

            assert recording.chosen == []

    def test_another_buttons_press_does_not_arm_a_left_release(self):
        """A right press on a button then a left release on it: the left release is lone."""
        with golden_game(scene_class=_GameBehindTheDialog, random_seed=1) as manager:
            dialog, recording = _open_the_dialog_over_a_game(manager)
            center = dialog.panel.button_rects_on_screen()[0].center

            _post_mouse(manager, pygame.MOUSEBUTTONDOWN, center, button=pygame.BUTTON_RIGHT)
            _post_mouse(manager, pygame.MOUSEBUTTONUP, center, button=pygame.BUTTON_LEFT)
            _post_mouse(manager, pygame.MOUSEBUTTONUP, center, button=pygame.BUTTON_RIGHT)

            assert recording.chosen == []

    def test_a_choice_is_made_exactly_for_a_press_and_release_on_one_button(self):
        """Over random clicks, a choice is made exactly when press and release share a button.

        The places are the buttons and two places off them; each choice is made once per click.
        """
        generator = random.Random(20261217)
        with golden_game(scene_class=_GameBehindTheDialog, random_seed=1) as manager:
            dialog, recording = _open_the_dialog_over_a_game(manager)
            labels = ['Save...', 'Quit without saving', 'Cancel']
            places = [rect.center for rect in dialog.panel.button_rects_on_screen()]
            places += [dialog.panel.rect.topleft, (5, 5)]
            for _ in range(60):
                pressed = generator.randrange(len(places))
                released = generator.randrange(len(places))
                before = list(recording.chosen)
                _click(manager, pressed_at=places[pressed], released_at=places[released])
                if pressed == released and pressed < len(labels):
                    assert recording.chosen == [*before, labels[pressed]]
                    # Choosing hands the game back: show a new dialog over it for the next click
                    dialog, _ = _open_the_dialog_over_a_game(manager, recording)
                    places[: len(labels)] = [
                        rect.center for rect in dialog.panel.button_rects_on_screen()
                    ]
                else:
                    assert recording.chosen == before


# What the stand-in save writes, and what was there before it
SAVED_TEXT = 'the drawing, saved\n'
EARLIER_TEXT = 'the earlier file, kept\n'


class _SavingGame(_CountingScene):
    """A stand-in game with a Save dialog whose ``on_save`` writes the file, as an editor's does."""

    NAME = 'SavingGame'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.saves_noted = 0
        self.errors_shown = []

    def save_dialog(self):
        """The Save dialog over this game, writing ``SAVED_TEXT`` to the confirmed path.

        Returns:
            SaveDialogScene: The dialog.

        """
        return SaveDialogScene(
            previous_scene=self,
            on_save=self.write_the_file,
            on_saved=self.note_saved,
            on_error=self.errors_shown.append,
        )

    @staticmethod
    def write_the_file(path: str) -> None:
        Path(path).write_text(SAVED_TEXT, encoding='utf-8')

    def note_saved(self):
        self.saves_noted += 1


class _PlayerAtTheSaveDialog:
    """The running stand-in game with its Save dialog open, driven through the engine's input."""

    def __init__(self, manager):
        self.manager = manager
        self.game = manager.active_scene
        assert isinstance(self.game, _SavingGame)

    def run_frames(self, *frame_events, frames=2):
        """Post the events through the engine's input path, then run frames."""
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS

        for event in frame_events:
            post_input_event(event)
        for _ in range(frames):
            self.manager.dt = FRAME_SECONDS
            self.manager.run_frame()

    def open_the_save_dialog(self):
        self.game.next_scene = self.game.save_dialog()
        self.run_frames()
        assert isinstance(self.manager.active_scene, SaveDialogScene)

    def type_text(self, text):
        self.run_frames(
            *(
                pygame.event.Event(event_type, key=ord(letter), mod=0, unicode=letter, scancode=0)
                for letter in text
                for event_type in (pygame.KEYDOWN, pygame.KEYUP)
            )
        )

    def press(self, key):
        self.run_frames(
            *(
                pygame.event.Event(event_type, key=key, mod=0, unicode='', scancode=0)
                for event_type in (pygame.KEYDOWN, pygame.KEYUP)
            )
        )

    def save_as(self, name):
        """Open the Save dialog, type the name and press Enter."""
        self.open_the_save_dialog()
        self.type_text(name)
        self.press(pygame.K_RETURN)


@pytest.fixture
def player_at_the_save_dialog(tmp_path, monkeypatch):
    """The stand-in game running in the frame harness, its working folder ``tmp_path``.

    Yields:
        _PlayerAtTheSaveDialog: The player.

    """
    from glitchygames.replay.tools.golden_traces import golden_game

    monkeypatch.chdir(tmp_path)
    with golden_game(scene_class=_SavingGame, random_seed=1) as manager:
        yield _PlayerAtTheSaveDialog(manager)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestSaveDialogAsksBeforeReplacing:
    """Save over a file that is there already asks first, with the confirmation dialog.

    It used to replace the file without a word
    (bugs/2026-12-17-save-replaces-a-file-without-asking.md).
    """

    def test_a_name_with_a_file_asks_and_writes_nothing_yet(
        self, player_at_the_save_dialog, tmp_path
    ):
        """The question names the file, its focus on Cancel; nothing is written while it asks."""
        (tmp_path / 'hero.toml').write_text(EARLIER_TEXT, encoding='utf-8')

        player_at_the_save_dialog.save_as('hero.toml')

        question = player_at_the_save_dialog.manager.active_scene
        assert isinstance(question, ConfirmationDialogScene)
        assert [choice.label for choice in question.choices] == [
            REPLACE_CHOICE_LABEL,
            KEEP_CHOICE_LABEL,
        ]
        assert question.focused_choice == question.cancel_choice == 1
        assert (tmp_path / 'hero.toml').read_text(encoding='utf-8') == EARLIER_TEXT
        assert player_at_the_save_dialog.game.saves_noted == 0
        player_at_the_save_dialog.press(pygame.K_ESCAPE)
        player_at_the_save_dialog.press(pygame.K_ESCAPE)

    def test_cancel_writes_nothing_and_keeps_the_name(self, player_at_the_save_dialog, tmp_path):
        """Esc on the question: back to the Save dialog, the name kept, the file as it was."""
        (tmp_path / 'hero.toml').write_text(EARLIER_TEXT, encoding='utf-8')
        player_at_the_save_dialog.save_as('hero.toml')

        player_at_the_save_dialog.press(pygame.K_ESCAPE)

        save_dialog = player_at_the_save_dialog.manager.active_scene
        assert isinstance(save_dialog, SaveDialogScene)
        assert save_dialog.dialog.input_box.text == 'hero.toml'
        assert (tmp_path / 'hero.toml').read_text(encoding='utf-8') == EARLIER_TEXT
        assert sorted(path.name for path in tmp_path.iterdir()) == ['hero.toml']
        assert player_at_the_save_dialog.game.saves_noted == 0
        player_at_the_save_dialog.press(pygame.K_ESCAPE)

    def test_replace_writes_notes_the_save_and_goes_back_to_the_game(
        self, player_at_the_save_dialog, tmp_path
    ):
        """Left to Replace, Enter: the file is written once, on_saved runs, the game is back."""
        (tmp_path / 'hero.toml').write_text(EARLIER_TEXT, encoding='utf-8')
        player_at_the_save_dialog.save_as('hero.toml')

        player_at_the_save_dialog.press(pygame.K_LEFT)
        player_at_the_save_dialog.press(pygame.K_RETURN)

        game = player_at_the_save_dialog.game
        assert player_at_the_save_dialog.manager.active_scene is game
        assert (tmp_path / 'hero.toml').read_text(encoding='utf-8') == SAVED_TEXT
        assert game.saves_noted == 1
        assert game.errors_shown == []
        assert (game.setups, game.cleanups) == (1, 0)

    def test_a_new_name_saves_without_a_question(self, player_at_the_save_dialog, tmp_path):
        """Nothing is there under the name: written at once, back to the game."""
        player_at_the_save_dialog.save_as('villain.toml')

        assert player_at_the_save_dialog.manager.active_scene is player_at_the_save_dialog.game
        assert (tmp_path / 'villain.toml').read_text(encoding='utf-8') == SAVED_TEXT
        assert player_at_the_save_dialog.game.saves_noted == 1

    def test_a_folder_of_that_name_asks_nothing_and_the_save_fails(
        self, player_at_the_save_dialog, tmp_path
    ):
        """A folder is no file to replace: no question; the save fails and says so, as before."""
        (tmp_path / 'hero.toml').mkdir()

        player_at_the_save_dialog.save_as('hero.toml')

        game = player_at_the_save_dialog.game
        assert player_at_the_save_dialog.manager.active_scene is game
        assert game.saves_noted == 0
        assert len(game.errors_shown) == 1
        assert game.errors_shown[0].startswith('Error saving hero.toml: ')
        assert (tmp_path / 'hero.toml').is_dir()

    def test_in_a_browser_a_name_saved_before_asks_nothing(
        self, player_at_the_save_dialog, tmp_path
    ):
        """Where the player gets a download, the page's copy is no file of theirs: no question.

        The name was saved before in this page; the save writes the page's copy again and hands
        it over, and the browser keeps the earlier download (it names the new one apart).
        """
        user_files = _RecordingUserFiles()
        install_user_files(user_files=user_files)
        (tmp_path / 'hero.toml').write_text(EARLIER_TEXT, encoding='utf-8')

        player_at_the_save_dialog.save_as('hero.toml')

        assert player_at_the_save_dialog.manager.active_scene is player_at_the_save_dialog.game
        assert (tmp_path / 'hero.toml').read_text(encoding='utf-8') == SAVED_TEXT
        assert user_files.saved_files == [Path('hero.toml')]
        assert player_at_the_save_dialog.game.saves_noted == 1
