#!/usr/bin/env python3
"""Dialog scene classes for GlitchyGames UI.

This module contains dialog scene classes that provide input dialogs
for various operations like saving, loading, and creating new files, and
``ConfirmationDialogScene``: a question with a row of choices, answered with the keyboard, a
controller or the mouse (Bitmappy's quit prompt is its first user).

Every dialog scene here is shown over another scene (its ``previous_scene``) and passes a quit
request on to it (``agrees_to_quit``), so a window close while a dialog is open is answered by the
scene the dialog belongs to.

A dialog hands its confirmed value to the callback it is given (``on_new_canvas``, ``on_load``,
``on_save``) and asks nothing else of the scene below, so it can be shown over any ``Scene``.
Without the callback a confirm only closes the dialog.
"""

from __future__ import annotations

import logging
import string
import sys
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.events.base import (
        ControllerButtonEvent,
        HashableEvent,
        KeyEvent,
        MouseButtonEvent,
    )

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.color import BLACK
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.fonts.font_manager import relative_font, render_label
from glitchygames.opacity import make_opaque
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scene import BuiltInScene
from glitchygames.sprites import BitmappySprite
from glitchygames.ui import InputDialog
from glitchygames.user_files import installed_user_files

LOG = logging.getLogger('game.ui.dialogs')
LOG.addHandler(logging.NullHandler())

# ConfirmationDialogScene's colors: the panel, its border, a button, the focused button (the one
# Enter, Space or a controller's A chooses), a button's border, and the text
CONFIRMATION_PANEL_COLOR = (40, 40, 40)
CONFIRMATION_BORDER_COLOR = (100, 100, 100)
CONFIRMATION_BUTTON_COLOR = (60, 60, 60)
CONFIRMATION_FOCUSED_BUTTON_COLOR = (40, 90, 160)
CONFIRMATION_BUTTON_BORDER_COLOR = (160, 160, 160)
CONFIRMATION_TEXT_COLOR = (255, 255, 255)
# Its font sizes (relative: --font-size scales them) and spacing, in screen pixels: the margin
# inside the panel, the gap between text lines and between buttons, a button's padding around its
# label, and the panel's border width
CONFIRMATION_TITLE_FONT_SIZE = 16
CONFIRMATION_TEXT_FONT_SIZE = 14
CONFIRMATION_BUTTON_FONT_SIZE = 14
CONFIRMATION_MARGIN = 20
CONFIRMATION_GAP = 12
CONFIRMATION_BUTTON_PADDING = 8
CONFIRMATION_BORDER_WIDTH = 2

# The platforms (sys.platform values) where a ':' in a file name is refused, and why
WINDOWS_PLATFORMS = frozenset({'win32', 'cygwin'})
MACOS_PLATFORM = 'darwin'

# A letter drive is the letter and its ':'; the extended and device forms put a prefix before it
LETTER_DRIVE_LENGTH = 2
EXTENDED_DRIVE_PREFIXES = ('\\\\?\\', '\\\\.\\')

_EXAMPLES_PREFIX_HINT = "The 'examples:' prefix was removed: type the sprite's path instead."

# The Save dialog's prompt after a refused name: short enough for its one-line prompt, and true
# on every platform that refuses (macOS refuses any ':', Windows one outside the drive letter)
REFUSED_FILE_NAME_PROMPT = "':' isn't allowed in this name"

# The Save dialog's question when a file of the name is there already. See the bug record
# bugs/2026-12-17-save-replaces-a-file-without-asking.md
REPLACE_QUESTION_MESSAGE = 'A file of that name is there already.'
REPLACE_CHOICE_LABEL = 'Replace'
KEEP_CHOICE_LABEL = 'Cancel'


def _is_letter_drive(drive: str) -> bool:
    r"""Say whether a PureWindowsPath drive is a drive letter and nothing else.

    That is 'C:' (also the drive of 'C:a' and 'C:/a'), or the extended or device form '\\?\C:'
    or '\\.\C:', with the letter in either case. A UNC drive ('\\server\share', or
    '\\?\UNC\server\share') is not one, even when its share name ends in ':'.

    Args:
        drive: The ``drive`` of a ``PureWindowsPath``

    Returns:
        bool: True when the drive is exactly a letter drive

    """
    letter_and_colon = drive
    for extended_prefix in EXTENDED_DRIVE_PREFIXES:
        if drive.startswith(extended_prefix):
            letter_and_colon = drive[len(extended_prefix) :]
            break
    return (
        len(letter_and_colon) == LETTER_DRIVE_LENGTH
        and letter_and_colon[0] in string.ascii_letters
        and letter_and_colon[1] == ':'
    )


def _file_name_problem(filename: str, *, platform: str = sys.platform) -> str | None:
    r"""Say why a file name cannot be saved on ``platform``, or None when it can.

    Windows (win32, cygwin): a ':' is allowed only in the drive designator ('C:\a.toml',
    'C:/a.toml', the drive-relative 'C:a.toml', the extended '\\?\C:\a.toml'). Anywhere else
    NTFS reads 'name:stream' as a hidden alternate data stream, so 'examples:foo.toml' would leave
    an empty file called 'examples'.

    macOS (darwin): any ':' is refused. The POSIX layer accepts it, but Finder shows ':' as '/'
    (a leftover of Classic Mac OS, where ':' was the path separator), so the file would appear
    under a confusing name.

    Every other platform (Linux, and emscripten, the browser, where Save is a download whose name
    the browser sanitizes): ':' is a legal character and is allowed.

    Args:
        filename: The file name, already stripped of surrounding whitespace
        platform: The sys.platform value to apply the rule of; this machine's by default

    Returns:
        str | None: The message to show the user, or None when the name is acceptable

    """
    if platform in WINDOWS_PLATFORMS:
        # PureWindowsPath splits off the drive: 'C:' for 'C:\a', 'C:/a' and 'C:a', and
        # '\\?\C:' for an extended path. Any other drive (UNC, '\\?\UNC\server\share') is no
        # drive designator: it stays in the remainder, where a ':' is refused too.
        drive = PureWindowsPath(filename).drive
        remainder = filename[len(drive) :] if _is_letter_drive(drive) else filename
        if ':' not in remainder:
            return None
        return (
            "':' is only allowed after a drive letter. A ':' elsewhere would hide the data in an "
            f'NTFS alternate data stream. {_EXAMPLES_PREFIX_HINT}'
        )

    if platform == MACOS_PLATFORM and ':' in filename:
        return (
            "':' isn't allowed in a file name on macOS (Finder shows it as '/'). "
            f'{_EXAMPLES_PREFIX_HINT}'
        )

    return None


def _get_save_path(filename: str) -> Path:
    """Get the path to save to for a filename.

    Args:
        filename: The filename, used as given apart from surrounding whitespace

    Returns:
        Path: The path where the file should be saved

    """
    save_path = Path(filename.strip())
    LOG.info('Save path: %s', save_path)
    return save_path


def _get_load_path(filename: str) -> Path:
    """Get the path to load from for a filename.

    Args:
        filename: The filename, used as given apart from surrounding whitespace

    Returns:
        Path: The path the file should be loaded from

    """
    load_path = Path(filename.strip())
    LOG.info('Load path: %s', load_path)
    return load_path


def _give_the_box_back_the_keys(*, dialog_scene: Scene, dialog: InputDialog) -> None:
    """At any button's release, wherever it is, give a dialog's text box the keys again.

    The one path of every dialog with a text box (New, Save, Load, Delete Animation and Delete
    Frame), called from its ``on_mouse_button_up_event``. A press of any button takes the keys
    (``Scene.on_mouse_button_down_event``), and the release gives them back. Delete Animation and
    Delete Frame did not, so after a click beside the box the next keys went nowhere and Escape did
    not close them (bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md).

    A release handed to a dialog already left gives its box nothing: no scene is left to take the
    keys back. The click that closes the dialog (Cancel, Confirm) ends here with the dialog still
    active (scenes change between events), and its ``cleanup()`` takes them back.

    Args:
        dialog_scene: The dialog's scene.
        dialog: Its dialog, whose text box gets the keys.

    """
    if dialog_scene.scene_manager.active_scene is dialog_scene:
        dialog.input_box.activate()


class InputConfirmationDialogScene(BuiltInScene):
    """Input Confirmation Dialog Scene.

    A dialog's callbacks run before it closes, and closing goes back to the previous scene. So a
    callback that wants another scene next sets the previous scene's ``next_scene``, or calls
    ``SceneManager.switch_to_scene``: the dialog's own ``next_scene`` is set as it closes.
    """

    log = LOG
    NAME = 'InputConfirmationDialog'
    DIALOG_TEXT = 'Would you like to do a thing?'
    CONFIRMATION_TEXT = 'Confirm'
    CANCEL_TEXT = 'Cancel'
    VERSION = ''
    # The scene below is paused, not cleaned up: coming back runs no setup() of it again,
    # which reopened Bitmappy's --file over the drawing
    # (bugs/2026-12-07-dialogs-rerun-editor-setup.md)
    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = True
    WHEEL_NOTCHES_ARE_CLICKS: ClassVar[bool] = False

    def __init__(
        self: Self,
        previous_scene: Scene,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the Input Confirmation Dialog Scene.

        Args:
            previous_scene (Scene): The previous scene.
            options (dict, optional): Options for the scene. Defaults to None.
            groups (pygame.sprite.LayeredDirty, optional): Sprite groups.
                   Defaults to pygame.sprite.LayeredDirty().


        """
        if groups is None:
            # Create a new LayeredDirty group specifically for the dialog
            groups = pygame.sprite.LayeredDirty()

        super().__init__(options=options, groups=groups)
        # Black behind the dialog (named: a scene that sets no background shows the test pattern)
        self.background_color = BLACK
        self.previous_scene: Scene = previous_scene

        # Create dialog with its own sprite group
        dialog_width = self.screen_width // 2
        dialog_height = self.screen_height // 2

        self.dialog = InputDialog(
            name=self.NAME,
            dialog_text=self.DIALOG_TEXT,  # Use this instance's DIALOG_TEXT
            confirm_text=self.CONFIRMATION_TEXT,
            cancel_text=self.CANCEL_TEXT,
            x=self.screen_width // 2 - (dialog_width // 2),
            y=self.screen_height // 2 - (dialog_height // 2),
            width=dialog_width,
            height=dialog_height,
            parent=self,
            groups=self.all_sprites,
        )
        # Set the dialog text
        # Use this instance's DIALOG_TEXT
        self.dialog.dialog_text_sprite.text_box.text = self.DIALOG_TEXT
        self.dialog.dialog_text_sprite.border_width = 0

    @override
    def setup(self: Self) -> None:
        """Set up the scene."""
        self.dialog.cancel_button.callbacks = {
            'on_left_mouse_button_up_event': self.on_cancel_event,
        }
        self.dialog.confirm_button.callbacks = {
            'on_left_mouse_button_up_event': self.on_confirm_event,
        }

        self.dialog.add(self.all_sprites)
        # The scene is active now: the box takes the focus, so the user can type at once
        self.dialog.input_box.activate()

    @override
    def cleanup(self: Self) -> None:
        """Cleanup the scene: the box gives up the focus, so the game gets its key repeat back."""
        self.dialog.input_box.deactivate()
        self.next_scene = None

    @override
    def agrees_to_quit(self: Self, event: HashableEvent) -> bool:
        """Pass a quit request on to the scene this dialog belongs to.

        Returns:
            bool: The previous scene's answer.

        """
        return self.previous_scene.agrees_to_quit(event)

    def dismiss(self: Self) -> None:
        """Dismiss the dialog: the box gives up the focus, so the game gets its key repeat back."""
        self.dialog.input_box.deactivate()
        # Set next scene before cleanup
        self.previous_scene.next_scene = None
        self.next_scene = self.previous_scene

        # Clear all sprites from our group
        self.all_sprites.empty()

        # Force the previous scene to redraw completely (its sprites pinned at 2 stay pinned)
        for sprite in self.previous_scene.all_sprites:
            mark_dirty_for_redraw(sprite)

    def on_cancel_event(self: Self, event: HashableEvent, trigger: object) -> None:
        """Handle the cancel event.

        Args:
            event (pygame.event.Event): The pygame event.
            trigger (object): The trigger object.


        """
        self.log.info('Cancel: event: %s, trigger: %s', event, trigger)
        self.dismiss()

    def on_confirm_event(self: Self, event: HashableEvent, trigger: object) -> None:
        """Handle confirm events."""
        self.log.info('Confirm: event: %s, trigger: %s', event, trigger)
        # Dismiss to restore the previous scene. The save, load and new-canvas dialogs
        # override this to hand the input box's text to their callback.
        self.dismiss()

    def on_input_box_submit_event(self: Self, control: object) -> None:
        """Handle the input box submit event.

        Args:
            control (object): The control object.


        """
        input_box_name = getattr(control, 'name', '')
        input_box_text = getattr(control, 'text', '')
        self.log.info('%s Got text input from: %s: %s', self.name, input_box_name, input_box_text)

    @override
    def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Handle the mouse button up event.

        Args:
            event (MouseButtonEvent): The pygame event.


        """
        _give_the_box_back_the_keys(dialog_scene=self, dialog=self.dialog)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Handle the key up event.

        Args:
            event (KeyEvent): The pygame event.


        """
        if self.dialog.input_box.is_active:
            self.dialog.on_key_up_event(event)
        elif event.key == pygame.K_TAB:
            self.dialog.input_box.activate()
        else:
            super().on_key_up_event(event)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Handle the key down event.

        Args:
            event (KeyEvent): The pygame event.


        """
        if self.dialog.input_box.is_active:
            self.dialog.on_key_down_event(event)
        else:
            super().on_key_down_event(event)


class NewCanvasDialogScene(InputConfirmationDialogScene):
    """New Canvas Dialog Scene."""

    log = LOG
    NAME = 'New Canvas Dialog'
    DIALOG_TEXT = 'Enter canvas size (WxH):'
    CONFIRMATION_TEXT = 'Create'
    CANCEL_TEXT = 'Cancel'

    def __init__(
        self: Self,
        previous_scene: Scene,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        *,
        on_new_canvas: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize the New Canvas Dialog Scene.

        Args:
            previous_scene (Scene): The previous scene.
            options (dict, optional): Options for the scene. Defaults to None.
            groups (pygame.sprite.LayeredDirty, optional): Sprite groups.
                   Defaults to pygame.sprite.LayeredDirty().
            on_new_canvas: Called with the size as typed (WxH, not checked here) when it is
                confirmed, before the dialog closes. None for nothing.


        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()
        super().__init__(previous_scene, options=options, groups=groups)
        self.on_new_canvas = on_new_canvas

    @override
    def on_confirm_event(self: Self, event: HashableEvent, trigger: object) -> None:
        """Handle the confirm event.

        Args:
            event (pygame.event.Event): The pygame event.
            trigger (object): The trigger object.


        """
        self.log.info('New Canvas: event: %s, trigger: %s', event, trigger)
        # Extract the text from the input box
        dimensions = self.dialog.input_box.text
        self.log.info('New Canvas dimensions: %s', dimensions)
        if self.on_new_canvas is not None:
            self.on_new_canvas(dimensions)
        self.dismiss()


class LoadDialogScene(InputConfirmationDialogScene):
    """Load Dialog Scene."""

    log = LOG
    NAME = 'Load Dialog'
    DIALOG_TEXT = 'Enter filename to load:'
    CONFIRMATION_TEXT = 'Load'
    CANCEL_TEXT = 'Cancel'
    VERSION = ''

    def __init__(
        self: Self,
        previous_scene: Scene,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        *,
        on_load: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize the Load Dialog Scene.

        Args:
            previous_scene (Scene): The previous scene.
            options (dict, optional): Options for the scene. Defaults to None.
            groups (pygame.sprite.LayeredDirty, optional): Sprite groups.
                   Defaults to pygame.sprite.LayeredDirty().
            on_load: Called with the file's path when it is confirmed, before the dialog closes.
                None for nothing.


        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(previous_scene, options=options, groups=groups)
        self.on_load = on_load

    @override
    def on_confirm_event(self: Self, event: HashableEvent, trigger: object) -> None:
        """Handle the confirm event.

        Args:
            event (pygame.event.Event): The pygame event.
            trigger (object): The trigger object.


        """
        self.log.info('Load File: event: %s, trigger: %s', event, trigger)
        # Get the filename from the input box text
        filename = self.dialog.input_box.text
        # The name is used as given, apart from surrounding whitespace
        load_path = _get_load_path(filename)
        LOG.info('Processed load path: %s', load_path)
        if self.on_load is not None:
            self.on_load(str(load_path))
        self.dismiss()


class SaveDialogScene(InputConfirmationDialogScene):
    """Save Dialog Scene."""

    log = LOG
    NAME = 'Save Dialog'
    DIALOG_TEXT = 'Enter filename to save:'
    CONFIRMATION_TEXT = 'Save'
    CANCEL_TEXT = 'Cancel'
    VERSION = ''

    def __init__(
        self: Self,
        previous_scene: Scene,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
        *,
        on_save: Callable[[str], None] | None = None,
        on_saved: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize the Save Dialog Scene.

        Args:
            previous_scene (Scene): The previous scene.
            options (dict, optional): Options for the scene. Defaults to None.
            groups (pygame.sprite.LayeredDirty, optional): Sprite groups.
                   Defaults to pygame.sprite.LayeredDirty().
            on_save: Called with the file's path when it is confirmed, to write the file. It
                raises OSError, ValueError or KeyError for a save that failed. None for nothing:
                a confirm then only closes the dialog, with nothing saved or handed over.
            on_saved: Called once after a save that worked, written and (where the game's files
                are not the player's) handed over; never after a refused name, a failed save or
                a refused hand-over. None for nothing. Bitmappy notes its drawing as saved here
                (its quit prompt then quits).
            on_error: Called with the message for the player when the name is refused, the save
                failed or the hand-over was refused. None for nothing: a failed save or hand-over,
                which the player is then not told of, is logged as an error; a refused name is
                not, as the dialog stays open and says so.


        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(previous_scene, options=options, groups=groups)
        self.on_save = on_save
        self.on_saved = on_saved
        self.on_error = on_error

    @override
    def on_confirm_event(self: Self, event: HashableEvent, trigger: object) -> None:
        """Handle the confirm event.

        Args:
            event (pygame.event.Event): The pygame event.
            trigger (object): The trigger object.


        """
        self.log.info('Save File: event: %s, trigger: %s', event, trigger)
        # Get the filename from the input box
        filename = self.dialog.input_box.text
        # A name with a ':' this platform cannot hold is refused before anything is written
        problem = _file_name_problem(filename.strip())
        if problem is not None:
            # The dialog stays open with the name kept, so it can be corrected in place
            # (BUGS.md #231). The prompt is one short line, so it gets the short reason; the
            # full message, with its hint, goes to on_error
            self.dialog.dialog_text_sprite.text_box.text = REFUSED_FILE_NAME_PROMPT
            self.log.info('Not saved: %s', problem)
            if self.on_error is not None:
                self.on_error(problem)
            return

        # The name is used as given, apart from surrounding whitespace
        save_path = _get_save_path(filename)
        LOG.info('Processed save path: %s', save_path)
        on_save = self.on_save
        if on_save is None:
            self.dismiss()
            return
        # A file there already is replaced only once the player says so; it used to be replaced
        # without a word (bugs/2026-12-17-save-replaces-a-file-without-asking.md). Where the
        # game's files are not the player's (a browser), the file here is the page's own copy and
        # the player gets a download, which replaces nothing of theirs: nothing to ask
        if installed_user_files() is None and save_path.is_file():
            self.log.info('Asking before replacing %s', save_path)
            self.next_scene = self._replace_question(on_save=on_save, save_path=save_path)
            return
        self._save(on_save=on_save, save_path=save_path)
        self.dismiss()

    def _replace_question(
        self: Self, *, on_save: Callable[[str], None], save_path: Path
    ) -> ConfirmationDialogScene:
        """Build the question asked before replacing a file: Replace, or Cancel (focused, Esc).

        Cancel comes back to this dialog, the name kept, to type another; Replace saves and goes
        back to the scene the dialog was shown over, as a save that needed no question does.

        Args:
            on_save: The dialog's ``on_save``, to write the file.
            save_path: The file there already.

        Returns:
            ConfirmationDialogScene: The question, shown over this dialog.

        """

        def replace() -> Scene:
            self._save(on_save=on_save, save_path=save_path)
            self.dismiss()
            return self.previous_scene

        question = ConfirmationDialogScene(
            previous_scene=self,
            title=f'Replace {save_path.name}?',
            message=REPLACE_QUESTION_MESSAGE,
            choices=[
                ConfirmationChoice(label=REPLACE_CHOICE_LABEL, on_choose=replace),
                ConfirmationChoice(label=KEEP_CHOICE_LABEL, on_choose=lambda: None),
            ],
            default_choice=1,
            cancel_choice=1,
            options=self.options,
        )
        question.background = self.background
        return question

    def _save(self: Self, *, on_save: Callable[[str], None], save_path: Path) -> None:
        """Save through ``on_save``, hand the file over, and report how it went.

        Args:
            on_save: The dialog's ``on_save``, to write the file.
            save_path: The file to write.

        """
        # on_save raises a failed save for this dialog to report through on_error: Bitmappy shows
        # it, keeps the drawing and goes on (it used to reach the engine's crash boundary and end
        # the editor, BUGS.md #217)
        try:
            on_save(str(save_path))
            # Where the game's files are not the player's (a browser), the saved file is handed
            # to the player (a download). A hand-over that fails raises OSError and is shown like
            # a failed save, not left to the engine's crash boundary (review M-1 of
            # bugs/2026-12-13-browser-failed-file-open-is-silent.md); the player has no copy, so
            # it does not count as saved
            user_files = installed_user_files()
            if user_files is not None:
                user_files.save_file(path=save_path)
        except (OSError, ValueError, KeyError) as error:
            self._report_failed_save(message=f'Error saving {save_path}: {error}')
        else:
            if self.on_saved is not None:
                self.on_saved()

    def _report_failed_save(self: Self, *, message: str) -> None:
        """Tell the owner why the save failed, to show the player; with no owner, log an error.

        Args:
            message: The message.

        """
        if self.on_error is None:
            # The dialog closes as after a save that worked, so the log is the only sign
            self.log.error('Not saved, and no on_error to tell the player: %s', message)
            return
        self.log.info('Not saved: %s', message)
        self.on_error(message)


class DeleteAnimationDialogScene(BuiltInScene):
    """Delete Animation Confirmation Dialog - requires typing exact name."""

    log = LOG
    NAME = 'DeleteAnimationDialog'
    # The scene below is paused, not cleaned up: coming back runs no setup() of it again,
    # which reopened Bitmappy's --file over the drawing
    # (bugs/2026-12-07-dialogs-rerun-editor-setup.md)
    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = True
    WHEEL_NOTCHES_ARE_CLICKS: ClassVar[bool] = False

    def __init__(
        self,
        previous_scene: Scene,
        animation_name: str,
        on_confirm_callback: Callable[[], None],
        *,
        on_cancel_callback: Callable[[], None] | None = None,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the Delete Animation Dialog Scene.

        Args:
            previous_scene: The previous scene to return to
            animation_name: The name of the animation to delete
            on_confirm_callback: Function to call when user confirms
            on_cancel_callback: Function to call when user cancels (optional)
            options: Options for the scene
            groups: Sprite groups

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(options=options, groups=groups)
        # Black behind the dialog (named: a scene that sets no background shows the test pattern)
        self.background_color = BLACK
        self.previous_scene: Scene = previous_scene
        self.animation_name = animation_name
        self.on_confirm_callback = on_confirm_callback
        self.on_cancel_callback = on_cancel_callback

        # Create dialog
        dialog_width = 500
        dialog_height = 200

        message = f"Type '{animation_name}' to confirm deletion:"

        self.dialog = InputDialog(
            name=self.NAME,
            dialog_text=message,
            confirm_text='Delete',
            cancel_text='Cancel',
            x=self.screen_width // 2 - (dialog_width // 2),
            y=self.screen_height // 2 - (dialog_height // 2),
            width=dialog_width,
            height=dialog_height,
            parent=self,
            groups=self.all_sprites,
        )
        self.dialog.dialog_text_sprite.text_box.text = message
        self.dialog.dialog_text_sprite.border_width = 0

    @override
    def setup(self) -> None:
        """Set up the scene."""
        self.dialog.cancel_button.callbacks = {
            'on_left_mouse_button_up_event': self.on_cancel_event,
        }
        self.dialog.confirm_button.callbacks = {
            'on_left_mouse_button_up_event': self.on_confirm_event,
        }
        self.dialog.add(self.all_sprites)
        # Activate input box so user can start typing immediately
        self.dialog.input_box.activate()

    @override
    def cleanup(self) -> None:
        """Clean up the scene: the box gives up the focus, so the game gets its key repeat back."""
        self.dialog.input_box.deactivate()

    @override
    def agrees_to_quit(self: Self, event: HashableEvent) -> bool:
        """Pass a quit request on to the scene this dialog belongs to.

        Returns:
            bool: The previous scene's answer.

        """
        return self.previous_scene.agrees_to_quit(event)

    def on_confirm_event(self, event: HashableEvent, trigger: object = None) -> None:  # ruff: ignore[unused-method-argument]
        """Handle confirm button click."""
        # Get the typed text
        typed_text = self.dialog.input_box.text.strip()

        # Validate that the typed text matches the animation name
        if typed_text == self.animation_name:
            LOG.info("DeleteAnimationDialog: User confirmed deletion of '%s'", self.animation_name)
            # Call the callback if provided
            self.on_confirm_callback()
            # Return to previous scene
            self.dialog.input_box.deactivate()
            self.scene_manager.switch_to_scene(self.previous_scene)
        else:
            LOG.warning(
                "DeleteAnimationDialog: Typed name '%s' does not match '%s'",
                typed_text,
                self.animation_name,
            )
            # Could show an error message here, but for now just do nothing
            # Clear the input box to let user try again
            self.dialog.input_box.text = ''

    def on_cancel_event(self, event: HashableEvent, trigger: object = None) -> None:  # ruff: ignore[unused-method-argument]
        """Handle cancel button click."""
        LOG.info('DeleteAnimationDialog: User cancelled')
        # Call the cancel callback if provided
        if self.on_cancel_callback:
            self.on_cancel_callback()
        # Return to previous scene
        self.dialog.input_box.deactivate()
        self.scene_manager.switch_to_scene(self.previous_scene)

    @override
    def on_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        """Give the box the keys back at any button's release (``_give_the_box_back_the_keys``)."""
        _give_the_box_back_the_keys(dialog_scene=self, dialog=self.dialog)

    @override
    def on_key_down_event(self, event: KeyEvent) -> None:
        """Handle the key down event."""
        if self.dialog.input_box.is_active:
            self.dialog.on_key_down_event(event)
        else:
            super().on_key_down_event(event)

    @override
    def on_key_up_event(self, event: KeyEvent) -> None:
        """Handle the key up event."""
        if self.dialog.input_box.is_active:
            self.dialog.on_key_up_event(event)
        elif event.key == pygame.K_TAB:
            self.dialog.input_box.activate()
        else:
            super().on_key_up_event(event)


class DeleteFrameDialogScene(BuiltInScene):
    """Delete Frame Confirmation Dialog - requires typing 'YES'."""

    log = LOG
    NAME = 'DeleteFrameDialog'
    # The scene below is paused, not cleaned up: coming back runs no setup() of it again,
    # which reopened Bitmappy's --file over the drawing
    # (bugs/2026-12-07-dialogs-rerun-editor-setup.md)
    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = True
    WHEEL_NOTCHES_ARE_CLICKS: ClassVar[bool] = False

    def __init__(
        self,
        previous_scene: Scene,
        animation_name: str,
        frame_index: int,
        on_confirm_callback: Callable[[], None],
        *,
        on_cancel_callback: Callable[[], None] | None = None,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the Delete Frame Dialog Scene.

        Args:
            previous_scene: The previous scene to return to
            animation_name: The name of the animation containing the frame
            frame_index: The index of the frame to delete
            on_confirm_callback: Function to call when user confirms
            on_cancel_callback: Function to call when user cancels (optional)
            options: Options for the scene
            groups: Sprite groups

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(options=options, groups=groups)
        # Black behind the dialog (named: a scene that sets no background shows the test pattern)
        self.background_color = BLACK
        self.previous_scene: Scene = previous_scene
        self.animation_name = animation_name
        self.frame_index = frame_index
        self.on_confirm_callback = on_confirm_callback
        self.on_cancel_callback = on_cancel_callback

        # Create dialog
        dialog_width = 500
        dialog_height = 200

        message1 = f"Delete this frame from '{animation_name}'?"
        message2 = "Type 'YES' to confirm:"

        self.dialog = InputDialog(
            name=self.NAME,
            dialog_text=message1,
            confirm_text='Delete',
            cancel_text='Cancel',
            x=self.screen_width // 2 - (dialog_width // 2),
            y=self.screen_height // 2 - (dialog_height // 2),
            width=dialog_width,
            height=dialog_height,
            parent=self,
            groups=self.all_sprites,
        )
        self.dialog.dialog_text_sprite.text_box.text = message1
        self.dialog.dialog_text_sprite.border_width = 0

        # Add second label for the confirmation prompt
        from glitchygames.ui import TextSprite

        dialog_text_rect = self.dialog.dialog_text_sprite.rect
        self.second_label = TextSprite(
            text=message2,
            x=int(dialog_text_rect.x),
            y=int(dialog_text_rect.y) + 30,  # Position below first label
            width=int(dialog_text_rect.width),
            height=20,
            groups=self.all_sprites,
        )
        self.second_label.border_width = 0
        self.second_label.background_color = self.dialog.dialog_text_sprite.background_color

    @override
    def setup(self) -> None:
        """Set up the scene."""
        self.dialog.cancel_button.callbacks = {
            'on_left_mouse_button_up_event': self.on_cancel_event,
        }
        self.dialog.confirm_button.callbacks = {
            'on_left_mouse_button_up_event': self.on_confirm_event,
        }
        self.dialog.add(self.all_sprites)
        # Activate input box so user can start typing immediately
        self.dialog.input_box.activate()

    @override
    def cleanup(self) -> None:
        """Clean up the scene: the box gives up the focus, so the game gets its key repeat back."""
        self.dialog.input_box.deactivate()

    @override
    def agrees_to_quit(self: Self, event: HashableEvent) -> bool:
        """Pass a quit request on to the scene this dialog belongs to.

        Returns:
            bool: The previous scene's answer.

        """
        return self.previous_scene.agrees_to_quit(event)

    def on_confirm_event(self, event: HashableEvent, trigger: object = None) -> None:  # ruff: ignore[unused-method-argument]
        """Handle confirm button click."""
        # Get the typed text
        typed_text = self.dialog.input_box.text.strip()

        # Validate that the typed text is "YES"
        if typed_text == 'YES':
            LOG.info(
                "DeleteFrameDialog: User confirmed deletion of frame %s from '%s'",
                self.frame_index,
                self.animation_name,
            )
            # Call the callback if provided
            self.on_confirm_callback()
            # Return to previous scene
            self.dialog.input_box.deactivate()
            self.scene_manager.switch_to_scene(self.previous_scene)
        else:
            LOG.warning("DeleteFrameDialog: Typed text '%s' does not match 'YES'", typed_text)
            # Clear the input box to let user try again
            self.dialog.input_box.text = ''

    def on_cancel_event(self, event: HashableEvent, trigger: object = None) -> None:  # ruff: ignore[unused-method-argument]
        """Handle cancel button click."""
        LOG.info('DeleteFrameDialog: User cancelled')
        # Call the cancel callback if provided
        if self.on_cancel_callback:
            self.on_cancel_callback()
        # Return to previous scene
        self.dialog.input_box.deactivate()
        self.scene_manager.switch_to_scene(self.previous_scene)

    @override
    def on_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        """Give the box the keys back at any button's release (``_give_the_box_back_the_keys``)."""
        _give_the_box_back_the_keys(dialog_scene=self, dialog=self.dialog)

    @override
    def on_key_down_event(self, event: KeyEvent) -> None:
        """Handle the key down event."""
        if self.dialog.input_box.is_active:
            self.dialog.on_key_down_event(event)
        else:
            super().on_key_down_event(event)

    @override
    def on_key_up_event(self, event: KeyEvent) -> None:
        """Handle the key up event."""
        if self.dialog.input_box.is_active:
            self.dialog.on_key_up_event(event)
        elif event.key == pygame.K_TAB:
            self.dialog.input_box.activate()
        else:
            super().on_key_up_event(event)


class ConfirmationChoice(BaseModel):
    """One button of a ConfirmationDialogScene.

    Attributes:
        label: The button's text.
        on_choose: Called when the button is chosen. It returns the scene to show next, or None
            to go back to the scene the dialog was shown over.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    label: str
    on_choose: Callable[[], Scene | None]


class ConfirmationDialogPanel(BitmappySprite):
    """The confirmation dialog's panel: a title, a message and a row of buttons, one focused.

    The panel sizes itself to its text and buttons and is centered on ``center``. The focused
    button is filled with ``CONFIRMATION_FOCUSED_BUTTON_COLOR``, the others with
    ``CONFIRMATION_BUTTON_COLOR``.
    """

    log = LOG

    def __init__(
        self: Self,
        *,
        title: str,
        message: str,
        labels: Sequence[str],
        center: tuple[int, int],
        groups: pygame.sprite.LayeredDirty[Any],
        on_button_clicked: Callable[[int], None] | None = None,
    ) -> None:
        """Lay out and draw the panel.

        Args:
            title: The question, on the first line.
            message: A line under it (may be empty).
            labels: The buttons' labels, left to right.
            center: The screen position the panel is centered on.
            groups: The sprite group to join.
            on_button_clicked: Called with a button's index when a left click began and ended
                on that button, or None for no one to tell.

        """
        self.on_button_clicked = on_button_clicked
        # The button the left press that is down landed on, or None (off every button)
        self.button_pressed: int | None = None
        self.title_surface = render_label(
            font=relative_font(size=CONFIRMATION_TITLE_FONT_SIZE),
            text=title,
            color=CONFIRMATION_TEXT_COLOR,
        )
        self.message_surface = render_label(
            font=relative_font(size=CONFIRMATION_TEXT_FONT_SIZE),
            text=message,
            color=CONFIRMATION_TEXT_COLOR,
        )
        button_font = relative_font(size=CONFIRMATION_BUTTON_FONT_SIZE)
        self.label_surfaces = [
            render_label(font=button_font, text=label, color=CONFIRMATION_TEXT_COLOR)
            for label in labels
        ]
        button_height = (
            max(surface.get_height() for surface in self.label_surfaces)
            + 2 * CONFIRMATION_BUTTON_PADDING
        )
        button_widths = [
            surface.get_width() + 4 * CONFIRMATION_BUTTON_PADDING for surface in self.label_surfaces
        ]
        row_width = sum(button_widths) + CONFIRMATION_GAP * (len(button_widths) - 1)
        width = 2 * CONFIRMATION_MARGIN + max(
            row_width, self.title_surface.get_width(), self.message_surface.get_width()
        )
        button_top = (
            CONFIRMATION_MARGIN
            + self.title_surface.get_height()
            + CONFIRMATION_GAP
            + self.message_surface.get_height()
            + 2 * CONFIRMATION_GAP
        )
        height = button_top + button_height + CONFIRMATION_MARGIN
        super().__init__(
            x=center[0] - width // 2,
            y=center[1] - height // 2,
            width=width,
            height=height,
            groups=groups,
        )
        # The buttons, in panel coordinates, centered as a row
        self.button_rects: list[pygame.Rect] = []
        button_left = (width - row_width) // 2
        for button_width in button_widths:
            self.button_rects.append(
                pygame.Rect(button_left, button_top, button_width, button_height)
            )
            button_left += button_width + CONFIRMATION_GAP
        self.focused_index = 0
        self.render()

    def button_rects_on_screen(self: Self) -> list[pygame.Rect]:
        """Return the buttons' rectangles in screen coordinates, left to right.

        Returns:
            list[pygame.Rect]: The rectangles.

        """
        return [button_rect.move(self.rect.topleft) for button_rect in self.button_rects]

    def button_at(self: Self, *, position: tuple[int, int]) -> int | None:
        """Return the index of the button at a screen position, or None off every button.

        Returns:
            int | None: The index.

        """
        for index, button_rect in enumerate(self.button_rects_on_screen()):
            if button_rect.collidepoint(position):
                return index
        return None

    @override
    def on_left_mouse_button_down_event(self: Self, event: MouseButtonEvent) -> None:
        """Note the button the press landed on (the scene hands the panel the press under it)."""
        self.button_pressed = self.button_at(position=event.pos)

    @override
    def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
        """Click the button this release landed on, if the press landed on it too.

        The scene hands the panel this release because it got the press (pointer capture,
        ``Scene.hand_press_to_sprites``), wherever the pointer is now. A press on one button
        let go of over another, or off every button, chooses neither.
        """
        pressed = self.button_pressed
        self.button_pressed = None
        if (
            pressed is not None
            and pressed == self.button_at(position=event.pos)
            and self.on_button_clicked is not None
        ):
            self.on_button_clicked(pressed)

    def focus(self: Self, *, index: int) -> None:
        """Focus a button and draw the change."""
        self.focused_index = index
        self.render()

    @override
    def render(self: Self, screen: pygame.Surface | None = None) -> None:
        """Draw the panel, its text and its buttons on its image, and mark it to be drawn."""
        self.image.fill(CONFIRMATION_PANEL_COLOR)
        pygame.draw.rect(
            self.image, CONFIRMATION_BORDER_COLOR, self.image.get_rect(), CONFIRMATION_BORDER_WIDTH
        )
        self.image.blit(self.title_surface, (CONFIRMATION_MARGIN, CONFIRMATION_MARGIN))
        self.image.blit(
            self.message_surface,
            (
                CONFIRMATION_MARGIN,
                CONFIRMATION_MARGIN + self.title_surface.get_height() + CONFIRMATION_GAP,
            ),
        )
        for index, (button_rect, label_surface) in enumerate(
            zip(self.button_rects, self.label_surfaces, strict=True)
        ):
            fill_color = (
                CONFIRMATION_FOCUSED_BUTTON_COLOR
                if index == self.focused_index
                else CONFIRMATION_BUTTON_COLOR
            )
            pygame.draw.rect(self.image, fill_color, button_rect)
            pygame.draw.rect(self.image, CONFIRMATION_BUTTON_BORDER_COLOR, button_rect, 1)
            self.image.blit(label_surface, label_surface.get_rect(center=button_rect.center))
        # On a display with per-pixel alpha (macOS) the image takes its format, and the labels'
        # transparent edges leave alpha 0, shown black (BUGS.md #142): the panel is opaque
        make_opaque(surface=self.image)
        mark_dirty_for_redraw(self)


class ConfirmationDialogScene(BuiltInScene):
    """A question with a row of choices, shown over the scene that asks it.

    The scene below is paused, not cleaned up (``PAUSES_PREVIOUS_SCENE``), so it comes back as
    it was, without a new ``setup()``. Controls:

    - Keyboard: Left and Right (or Tab) move the focus round the row, Enter or Space chooses the
      focused button, Esc chooses the cancel button. No key release quits from here.
    - Controller: D-pad Left and Right move the focus, A chooses it, B cancels.
    - Mouse: a left click pressed and released on the same button chooses it (the panel is
      handed the press under it, so its release follows it: ``Scene.hand_press_to_sprites``).

    Choosing runs the choice's ``on_choose`` and goes to the scene it returns, or back to the
    scene below when it returns None. A quit request (a window close) is passed on to the scene
    below (``agrees_to_quit``).
    """

    log = LOG
    NAME = 'ConfirmationDialog'
    PAUSES_PREVIOUS_SCENE: ClassVar[bool] = True
    WHEEL_NOTCHES_ARE_CLICKS: ClassVar[bool] = False

    def __init__(
        self: Self,
        previous_scene: Scene,
        *,
        title: str,
        message: str,
        choices: Sequence[ConfirmationChoice],
        cancel_choice: int,
        default_choice: int = 0,
        options: dict[str, Any] | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Build the dialog.

        Args:
            previous_scene: The scene the dialog is shown over, and goes back to.
            title: The question.
            message: A line under the question (may be empty).
            choices: The buttons, left to right.
            cancel_choice: The index of the choice Esc and a controller's B choose.
            default_choice: The index of the choice focused at first.
            options: Options for the scene.
            groups: The sprite group, or None for a new one.

        Raises:
            ValueError: If there are no choices, or either index is not one of theirs.

        """
        if not choices:
            message_text = 'A confirmation dialog needs at least one choice'
            raise ValueError(message_text)
        for what, index in (('default', default_choice), ('cancel', cancel_choice)):
            if not 0 <= index < len(choices):
                message_text = f'The {what} choice {index} is not one of the {len(choices)} choices'
                raise ValueError(message_text)
        if groups is None:
            groups = pygame.sprite.LayeredDirty()
        super().__init__(options=options, groups=groups)
        # Black behind the dialog (named: a scene that sets no background shows the test pattern)
        self.background_color = BLACK
        self.previous_scene: Scene = previous_scene
        self.choices = tuple(choices)
        self.cancel_choice = cancel_choice
        self.panel = ConfirmationDialogPanel(
            title=title,
            message=message,
            labels=[choice.label for choice in self.choices],
            center=(self.screen_width // 2, self.screen_height // 2),
            groups=self.all_sprites,
            on_button_clicked=lambda index: self.choose(index=index),
        )
        self.panel.focus(index=default_choice)

    @property
    def focused_choice(self: Self) -> int:
        """The index of the focused choice."""
        return self.panel.focused_index

    def _move_focus(self: Self, *, step: int) -> None:
        """Move the focus ``step`` buttons along the row, wrapping round."""
        self.panel.focus(index=(self.focused_choice + step) % len(self.choices))

    def choose(self: Self, *, index: int) -> None:
        """Choose a choice: leave the dialog for the scene its action returns, or the one below.

        Args:
            index: The choice's index.

        """
        choice = self.choices[index]
        self.log.info('Confirmation dialog: chose %r', choice.label)
        # The scene below asked for this dialog through its next_scene: clear it, or it would
        # switch straight back here
        self.previous_scene.next_scene = None
        next_scene = choice.on_choose()
        # Back to the scene below: the switch repaints the whole screen, so nothing of the dialog
        # stays drawn over it
        self.next_scene = next_scene if next_scene is not None else self.previous_scene

    @override
    def agrees_to_quit(self: Self, event: HashableEvent) -> bool:
        """Pass a quit request on to the scene this dialog was shown over.

        Returns:
            bool: The previous scene's answer.

        """
        return self.previous_scene.agrees_to_quit(event)

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Move the focus, choose the focused button, or cancel."""
        if event.key in {pygame.K_RIGHT, pygame.K_TAB}:
            self._move_focus(step=1)
        elif event.key == pygame.K_LEFT:
            self._move_focus(step=-1)
        elif event.key in {pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE}:
            self.choose(index=self.focused_choice)
        elif event.key == pygame.K_ESCAPE:
            self.choose(index=self.cancel_choice)

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Do nothing: only a choice ends the dialog (the base scene would quit on Esc or Q)."""
        self.log.debug('%s: key up %s', type(self), event)

    @override
    def on_controller_button_down_event(self: Self, event: ControllerButtonEvent) -> None:
        """Move the focus with the D-pad, choose with A, cancel with B."""
        if event.button == pygame.CONTROLLER_BUTTON_DPAD_RIGHT:
            self._move_focus(step=1)
        elif event.button == pygame.CONTROLLER_BUTTON_DPAD_LEFT:
            self._move_focus(step=-1)
        elif event.button == pygame.CONTROLLER_BUTTON_A:
            self.choose(index=self.focused_choice)
        elif event.button == pygame.CONTROLLER_BUTTON_B:
            self.choose(index=self.cancel_choice)
