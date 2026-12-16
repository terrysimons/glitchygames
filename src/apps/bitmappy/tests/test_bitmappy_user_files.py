"""Bitmappy where the game's files are not the player's (a browser: glitchygames/user_files.py)."""

from __future__ import annotations

import shutil

import pytest

from bitmappy import SPRITE_CONFIG_DIR
from glitchygames.user_files import install_user_files

# A real sprite file from Bitmappy's sprite library (package data), named 'bttlaxe.get' in its
# [sprite] table
SPRITE_FILE = SPRITE_CONFIG_DIR / 'battle_axe.8-bit+.sprite.gg.toml'


class RecordingUserFiles:
    """Stands in for a browser's user files: records what the editor asks the player for."""

    def __init__(self):
        """Start with no requests."""
        self.open_requests = []

    def open_file(self, *, accepted_extensions, on_opened, on_failed):
        self.open_requests.append((tuple(accepted_extensions), on_opened, on_failed))

    def save_file(self, *, path):
        raise AssertionError(path)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestLoadThroughUserFiles:
    """Load asks the player for one of their own files instead of a typed name."""

    def test_load_opens_the_players_file_picker_for_sprite_files(self, bitmap_editor):
        user_files = RecordingUserFiles()
        install_user_files(user_files=user_files)
        scene_before = bitmap_editor.next_scene

        bitmap_editor.on_load_dialog_event(None)

        ((accepted_extensions, on_opened, on_failed),) = user_files.open_requests
        assert accepted_extensions == ('.toml',)
        assert on_opened == bitmap_editor.load_opened_file
        assert on_failed == bitmap_editor.show_open_failure
        assert bitmap_editor.next_scene is scene_before

    def test_without_user_files_load_asks_for_a_name(self, bitmap_editor):
        """The desktop's way: the Load dialog."""
        bitmap_editor.on_load_dialog_event(None)

        assert type(bitmap_editor.next_scene).__name__ == 'LoadDialogScene'

    def test_the_opened_file_is_loaded_into_the_canvas(self, bitmap_editor, tmp_path):
        """What the picker copied in is loaded as the canvas's sprite."""
        opened_copy = tmp_path / 'from the player.toml'
        shutil.copy(SPRITE_FILE, opened_copy)
        sprite_before = bitmap_editor.canvas.animated_sprite

        bitmap_editor.load_opened_file(opened_copy)

        assert bitmap_editor.canvas.animated_sprite is not sprite_before
        assert bitmap_editor.canvas.animated_sprite.name == 'bttlaxe.get'

    def test_a_file_that_could_not_be_opened_is_shown_where_a_load_error_shows(
        self, bitmap_editor, mocker
    ):
        """The picker's copy failed: the player reads why in the debug text; the drawing stays.

        Through the canvas's report_load_failure, the one reporter a desktop load uses too; the
        page has logged it already, so the editor logs nothing more (review I-1).
        """
        sprite_before = bitmap_editor.canvas.animated_sprite
        reporter = mocker.spy(bitmap_editor.canvas, 'report_load_failure')
        error = OSError('NotReadableError: the file could not be read')

        bitmap_editor.show_open_failure('from the player.toml', error)

        reporter.assert_called_once_with(file_name='from the player.toml', error=error)
        # Compare the words, whatever the spaces between them
        assert ' '.join(bitmap_editor.debug_text.text.split()) == (
            'Error loading sprite: NotReadableError: the file could not be read '
            '(from the player.toml)'
        )
        assert bitmap_editor.canvas.animated_sprite is sprite_before

    def test_a_missing_copy_is_shown_by_the_players_file_name_not_the_pages_path(
        self, bitmap_editor
    ):
        """A FileNotFoundError from the browser's copy names the player's file, not the page's path.

        Its text is the path inside Pyodide's file system, which the player never chose (review
        N-4 of bugs/2026-12-13-browser-failed-file-open-is-silent.md).
        """
        error = FileNotFoundError(
            2, 'No such file or directory', '/home/pyodide/opened/from the player.toml'
        )

        bitmap_editor.show_open_failure('from the player.toml', error)

        assert ' '.join(bitmap_editor.debug_text.text.split()) == (
            'Error: File not found - from the player.toml'
        )
        assert '/home/pyodide' not in bitmap_editor.debug_text.text
