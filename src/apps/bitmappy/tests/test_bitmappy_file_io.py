"""Tests for bitmappy.file_io.FileIOManager.

Covers drop handling (film strips, the canvas, PNG and TOML files), the PNG-to-TOML conversion
pipeline on real PNG files written to tmp_path, TOML validation, and loading a converted sprite's
first frame into the canvas.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import inspect
import logging
import os
import sys
import tempfile
import tomllib
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import pygame
import pytest
from _pytest.assertion import rewrite
from src.apps.bitmappy.tests.real_editor_support import write_sprite_of_colored_animations
from src.apps.bitmappy.tests.replacement_guard_support import EditorWithNothingUnsaved
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_with_posted_input,
)

from bitmappy.canvas_fit import CANVAS_AREA_MAXIMUM_WIDTH, available_canvas_height
from bitmappy.constants import LARGE_SPRITE_DIMENSION
from bitmappy.drop_answer import DropAnswer, DropOutcome, not_mine, refused, taken
from bitmappy.file_io import FileIOManager
from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames import events
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.ui.dialogs import (
    ConfirmationDialogScene,
    LoadDialogScene,
    NewCanvasDialogScene,
    SaveDialogScene,
)
from glitchygames.ui.menus import MenuItem
from glitchygames.user_files import install_user_files
from tests.running_game_support import ExpectedDiscards, key_event

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from bitmappy.protocols import DropTarget

# A minimal valid converted sprite, as the PNG conversion writes it
CONVERTED_TOML = (
    '[sprite]\nname = "imported_from_x"\npixels = """\n#\n"""\n\n'
    '[colors]\n[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n'
)


def _write_png(*, path: Path, size: tuple[int, int], fill: tuple[int, ...]) -> Path:
    """Write a solid-color PNG file.

    Returns:
        The path written.

    """
    # Explicit depths: a plain Surface takes the display's format, which has an alpha channel
    # on real video drivers, so an RGB fill would be saved as RGBA there
    surface = (
        pygame.Surface(size, pygame.SRCALPHA, 32) if len(fill) == 4 else pygame.Surface(size, 0, 24)
    )
    surface.fill(fill)
    pygame.image.save(surface, str(path))
    return path


def _drawn_colors(*, sprite_text: str) -> list[tuple[int, int, int, int]]:
    """Return every pixel's color as the sprite text declares it, alpha 255 when unwritten.

    Returns:
        The pixels' (red, green, blue, alpha) colors, row by row.

    """
    document = tomllib.loads(sprite_text)
    colors = {
        glyph: (color['red'], color['green'], color['blue'], color.get('alpha', 255))
        for glyph, color in document['colors'].items()
    }
    return [colors[glyph] for glyph in document['sprite']['pixels'].replace('\n', '')]


def _drop_event(*, file_path: Path | str) -> events.DropFileEvent:
    """Build the DROPFILE event pygame posts for a dropped file.

    Returns:
        The event.

    """
    return events.DropFileEvent(pygame.DROPFILE, file=str(file_path))


class StandInStrip:
    """A film strip that answers a drop with its handler (``protocols.DropTarget``)."""

    def __init__(self, *, handler: Callable[[events.DropFileEvent], DropAnswer]) -> None:
        """Hold the handler the drop is given to."""
        self.handler = handler

    def on_drop_file_event(self, event: events.DropFileEvent) -> DropAnswer:
        """Give the drop to the handler.

        Returns:
            What the handler returns: the strip's answer.

        """
        return self.handler(event)


class StandInEditor(EditorWithNothingUnsaved):
    """An editor with only what FileIOManager reads (``protocols.FileIOEditorContext``).

    No canvas is None, as an editor still being built has none.
    """

    def __init__(
        self,
        *,
        canvas: StandInCanvas | None = None,
        film_strip_sprites: dict[str, DropTarget] | None = None,
    ) -> None:
        """Hold the canvas and the film strips."""
        self.canvas = canvas
        self.film_strip_sprites: dict[str, DropTarget] = film_strip_sprites or {}


def _declines(event: events.DropFileEvent) -> DropAnswer:
    """A strip's handler for a drop that is not on it.

    Returns:
        DropAnswer: Not mine.

    """
    return not_mine()


class StandInCanvas:
    """The editor's canvas as FileIOManager uses it (``protocols.FileIOCanvas``).

    A drop target (where it is and its size in pixels) and what loads a file. Its ``pixels`` start
    empty: the canvas's own load sets them, so a test sees whether the drop wrote any.
    """

    def __init__(
        self,
        *,
        rect: pygame.Rect | None = None,
        pixels_across: int = 32,
        pixels_tall: int = 32,
    ) -> None:
        """Hold where the canvas is and its size; start with no pixels."""
        self.rect = rect
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self.loaded_paths: list[str] = []
        self.read_paths: list[str] = []
        self.pixels: list[tuple[int, ...]] = []
        self.dirty = 0
        self.redraw_count = 0
        self.border_updates = 0
        self.reported_failures: list[tuple[str, Exception]] = []
        self.reported_refusals: list[tuple[str, str]] = []

    def read_file_for_loading(self, event: events.HashableEvent | str) -> AnimatedSprite | None:
        """Read the file: a sprite the load is then given back (this stand-in loads its own).

        Returns:
            AnimatedSprite: What the file holds.

        """
        self.read_paths.append(str(event))
        return AnimatedSprite()

    def on_load_file_event(
        self, event: events.HashableEvent | str, *, read_sprite: AnimatedSprite | None = None
    ) -> bool:
        """Remember the requested file.

        Returns:
            True: the load finished.

        """
        self.loaded_paths.append(str(event))
        return True

    def _update_border_thickness(self) -> None:
        """Count border updates."""
        self.border_updates += 1

    def report_load_failure(self, *, file_name: str, error: Exception) -> None:
        """Record a failed load the canvas would show the player."""
        self.reported_failures.append((file_name, error))

    def report_refused_drop(self, *, file_name: str, reason: str) -> None:
        """Record a refused drop the canvas would show the player."""
        self.reported_refusals.append((file_name, reason))

    def request_redraw(self) -> None:
        """Count repaint requests and mark the canvas, as the real canvas's request does."""
        self.redraw_count += 1
        self.dirty = 1


@pytest.fixture
def restore_onion_skinning():
    """Restore the global onion skinning manager's state after the test.

    Yields:
        The global onion skinning manager.

    """
    manager = get_onion_skinning_manager()
    saved_global = manager.global_onion_skinning_enabled
    saved_frames = {name: dict(states) for name, states in manager.onion_skinning_enabled.items()}
    yield manager
    manager.global_onion_skinning_enabled = saved_global
    manager.onion_skinning_enabled.clear()
    manager.onion_skinning_enabled.update(saved_frames)


class TestOnDropFileEvent:
    """Test on_drop_file_event routing.

    A file is dropped on the running editor as the player's input, through the engine's frame;
    spies on the real film strips and canvas read what each was asked.
    """

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy.file_io', 'Could not get file size')
    def test_missing_file_is_ignored(self, tmp_path, mocker):
        """A path that cannot be stat'ed stops the drop before any handler runs."""
        with running_editor_with_posted_input(RunningEditor) as editor:
            editor.settle()
            strip_asked = mocker.spy(editor.strip_sprite('strip_1'), 'on_drop_file_event')

            editor.drop_file_at(
                tmp_path / 'missing.png',
                position=editor.frame_position(animation='strip_1', frame=0),
            )

            # The film strip was never asked about a file that does not exist
            strip_asked.assert_not_called()

    @pytest.mark.draws_frames
    def test_film_strip_that_handles_the_drop_wins(self, tmp_path, mocker):
        """The first film strip returning True consumes the drop; the canvas is not asked.

        The sprite has two animations, so two strips: the drop is on the second, and the first
        declines it.
        """
        dropped_file = _write_png(path=tmp_path / 'frame.png', size=(2, 2), fill=(10, 20, 30))
        with running_editor_with_posted_input(RunningEditor) as editor:
            editor.scene.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path, animation_names=['declines', 'handles']
                )
            )
            editor.settle()
            declines = mocker.spy(editor.strip_sprite('declines'), 'on_drop_file_event')
            handles = mocker.spy(editor.strip_sprite('handles'), 'on_drop_file_event')

            editor.drop_file_at(
                dropped_file, position=editor.frame_position(animation='handles', frame=0)
            )

            assert declines.spy_return.outcome is DropOutcome.NOT_MINE
            handled_events = [call.args[0] for call in handles.call_args_list]
            assert [event.file for event in handled_events] == [str(dropped_file)]
            assert handles.spy_return.outcome is DropOutcome.TAKEN

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error in film strip drop handler'
    )
    def test_film_strip_error_ends_the_drop_as_a_refusal_with_its_error(self, tmp_path):
        """A film strip that raises refuses the drop with its error; the next strip is not asked."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        handled_events: list[object] = []

        def broken(event: events.DropFileEvent) -> DropAnswer:
            msg = 'broken strip'
            raise ValueError(msg)

        def handle(event: events.DropFileEvent) -> DropAnswer:
            handled_events.append(event)
            return taken()

        editor = StandInEditor(
            film_strip_sprites={
                'broken': StandInStrip(handler=broken),
                'handles': StandInStrip(handler=handle),
            },
        )

        answer = FileIOManager(editor)._try_film_strip_drop(_drop_event(file_path=dropped_file))

        assert answer.outcome is DropOutcome.REFUSED
        assert isinstance(answer.error, ValueError)
        assert str(answer.error) == 'broken strip'
        assert handled_events == []

    def test_a_strip_that_refuses_the_drop_ends_the_pass(self):
        """A refusal is an answer: the strips after it are not asked."""
        asked_after: list[object] = []

        def refuses(event: events.DropFileEvent) -> DropAnswer:
            return refused(reason='no')

        def asked(event: events.DropFileEvent) -> DropAnswer:
            asked_after.append(event)
            return taken()

        editor = StandInEditor(
            film_strip_sprites={
                'refuses': StandInStrip(handler=refuses),
                'asked': StandInStrip(handler=asked),
            },
        )

        answer = FileIOManager(editor)._try_film_strip_drop(_drop_event(file_path='x'))

        assert answer.outcome is DropOutcome.REFUSED
        assert answer.reason == 'no'
        assert asked_after == []

    def test_no_film_strip_handles_it_answers_not_mine(self):
        """With every strip saying not mine, the film strip pass says not mine."""
        editor = StandInEditor(film_strip_sprites={'declines': StandInStrip(handler=_declines)})

        answer = FileIOManager(editor)._try_film_strip_drop(_drop_event(file_path='x'))

        assert answer.outcome is DropOutcome.NOT_MINE

    @pytest.mark.draws_frames
    def test_toml_dropped_on_the_canvas_is_loaded(self, tmp_path, mocker):
        """A TOML file dropped over the canvas is loaded into the canvas sprite."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        with running_editor_with_posted_input(RunningEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(dropped_file, position=editor.scene.canvas.rect.center)

            assert canvas_sprite.loaded_paths() == [str(dropped_file)]

    @pytest.mark.draws_frames
    def test_drop_outside_the_canvas_is_ignored(self, tmp_path, mocker):
        """A file dropped away from the canvas loads nothing."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(dropped_file, position=editor.empty_place())

            assert canvas_sprite.loaded_paths() == []

    @pytest.mark.draws_frames
    def test_png_dropped_on_the_canvas_is_handed_to_the_canvas_unconverted(self, tmp_path, mocker):
        """A PNG over the canvas goes to the canvas's load, which converts it as Load does.

        Nothing is written beside it (it used to be converted to a TOML next to it:
        bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md).
        """
        png_path = _write_png(path=tmp_path / 'block.png', size=(2, 2), fill=(10, 20, 30))
        with running_editor_with_posted_input(
            RunningEditor, extra_arguments=['--size', '2x2']
        ) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(png_path, position=editor.scene.canvas.rect.center)

            assert canvas_sprite.loaded_paths() == [str(png_path)]
            assert sorted(path.name for path in tmp_path.iterdir()) == ['block.png']

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy.file_io', 'Could not get file size')
    def test_a_dropped_file_that_cannot_be_read_is_reported_to_the_player(self, tmp_path, mocker):
        """A file gone before it could be read: the canvas reports it, nothing is loaded."""
        with running_editor_with_posted_input(RunningEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(tmp_path / 'gone.toml', position=editor.scene.canvas.rect.center)

            assert canvas_sprite.loaded_paths() == []
            ((file_name, error),) = canvas_sprite.reported_failures()
            assert file_name == str(tmp_path / 'gone.toml')
            assert isinstance(error, FileNotFoundError)

    @pytest.mark.draws_frames
    def test_unsupported_file_type_is_ignored(self, tmp_path, mocker):
        """A dropped .txt file over the canvas loads nothing."""
        text_file = tmp_path / 'notes.txt'
        text_file.write_text('hello', encoding='utf-8')
        with running_editor_with_posted_input(RunningEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(text_file, position=editor.scene.canvas.rect.center)

            assert canvas_sprite.loaded_paths() == []


class _WatchedCanvas:
    """Spies on the running editor's real canvas: the files it was asked to load, and reported."""

    def __init__(self, editor: RunningEditor, mocker) -> None:
        """Settle the editor, then spy on its canvas's load and its failure report."""
        editor.settle()
        canvas = editor.scene.canvas
        self._loads = mocker.spy(canvas, 'on_load_file_event')
        self._reports = mocker.spy(canvas, 'report_load_failure')

    def loaded_paths(self) -> list[str]:
        """The files the canvas was asked to load, in order.

        Returns:
            list[str]: Their paths.

        """
        return [str(call.args[0]) for call in self._loads.call_args_list]

    def reported_failures(self) -> list[tuple[str, Exception]]:
        """The failed loads the canvas reported to the player: (file name, error).

        Returns:
            list[tuple[str, Exception]]: The reports, in order.

        """
        return [
            (call.kwargs['file_name'], call.kwargs['error'])
            for call in self._reports.call_args_list
        ]


class TestConvertPngToBitmappy:
    """Test the PNG-to-TOML conversion pipeline."""

    def test_png_matching_the_canvas_converts_its_colors(self, tmp_path):
        """A canvas-sized two-color PNG becomes a TOML with one glyph per color."""
        png_path = tmp_path / 'two.png'
        surface = pygame.Surface((2, 1))
        surface.set_at((0, 0), (0, 0, 0))
        surface.set_at((1, 0), (255, 255, 255))
        pygame.image.save(surface, str(png_path))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=2, pixels_tall=1))

        sprite_text = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        # In memory: nothing is written beside the picture
        assert sorted(path.name for path in tmp_path.iterdir()) == ['two.png']
        data = tomllib.loads(sprite_text)
        assert data['sprite']['name'] == 'imported_from_two'
        assert data['sprite']['pixels'] == '.a\n'
        assert data['colors'] == {
            '.': {'red': 0, 'green': 0, 'blue': 0},
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
            'a': {'red': 255, 'green': 255, 'blue': 255},
        }

    def test_png_is_resized_to_the_default_size_without_a_canvas(self, tmp_path):
        """Without a canvas the image is scaled to 32x32."""
        png_path = _write_png(path=tmp_path / 'small.png', size=(4, 4), fill=(1, 2, 3))

        sprite_text = FileIOManager(StandInEditor()).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        pixels = tomllib.loads(sprite_text)['sprite']['pixels']
        rows = pixels.rstrip('\n').split('\n')
        assert len(rows) == 32
        assert all(row == '.' * 32 for row in rows)

    def test_transparent_pixels_map_to_the_transparency_key(self, tmp_path, caplog):
        """An alpha-0 pixel becomes the key, never an opaque color (#92), and is counted."""
        png_path = tmp_path / 'alpha.png'
        surface = pygame.Surface((2, 1), pygame.SRCALPHA)
        surface.set_at((0, 0), (0, 0, 0, 0))
        surface.set_at((1, 0), (0, 0, 0, 255))
        pygame.image.save(surface, str(png_path))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=2, pixels_tall=1))
        caplog.set_level(logging.INFO, logger='game')

        sprite_text = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        data = tomllib.loads(sprite_text)
        assert data['sprite']['pixels'] == '█.\n'
        assert data['colors'] == {
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
            '.': {'red': 0, 'green': 0, 'blue': 0},
        }
        assert 'Found 1 transparent pixels (alpha 0), mapped to the transparency key' in caplog.text

    def test_opaque_white_next_to_a_transparent_pixel_stays_white(self, tmp_path):
        """An opaque white pixel next to a transparent one keeps its color."""
        png_path = tmp_path / 'white.png'
        surface = pygame.Surface((2, 1), pygame.SRCALPHA)
        surface.set_at((0, 0), (255, 255, 255, 255))
        surface.set_at((1, 0), (0, 0, 0, 0))
        pygame.image.save(surface, str(png_path))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=2, pixels_tall=1))

        sprite_text = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        data = tomllib.loads(sprite_text)
        assert data['sprite']['pixels'] == '.█\n'
        assert data['colors']['.'] == {'red': 255, 'green': 255, 'blue': 255}

    def test_transparency_survives_resizing_to_the_canvas(self, tmp_path):
        """A resized alpha PNG keeps its transparent half transparent (#92)."""
        png_path = tmp_path / 'wide.png'
        surface = pygame.Surface((4, 2), pygame.SRCALPHA)
        surface.fill((0, 0, 0, 255))
        surface.fill((0, 0, 0, 0), pygame.Rect(0, 0, 2, 2))
        pygame.image.save(surface, str(png_path))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=2, pixels_tall=1))

        sprite_text = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        data = tomllib.loads(sprite_text)
        assert data['sprite']['pixels'] == '█.\n'

    def test_opaque_pixels_of_an_alpha_png_keep_their_color(self, tmp_path):
        """An alpha PNG whose pixels are all opaque converts without magenta."""
        png_path = _write_png(path=tmp_path / 'opaque.png', size=(1, 1), fill=(9, 8, 7, 255))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=1, pixels_tall=1))

        sprite_text = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        data = tomllib.loads(sprite_text)
        assert data['colors'] == {
            '.': {'red': 9, 'green': 8, 'blue': 7},
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }

    def test_only_alpha_zero_becomes_the_key_and_every_other_pixel_keeps_its_color(self, tmp_path):
        """Opaque magenta stays a visible color, alpha 0 is the key, partial alpha is kept.

        Sprite format version 2: only alpha 0 hides. The import used to flatten the image onto
        white and key colors by red, green and blue alone, so opaque magenta became the key and
        a half-transparent pixel became an opaque, whitened color.
        """
        png_path = tmp_path / 'four.png'
        source_colors = [(255, 0, 255, 255), (0, 0, 0, 0), (200, 10, 10, 255), (10, 200, 10, 128)]
        surface = pygame.Surface((4, 1), pygame.SRCALPHA)
        for x, color in enumerate(source_colors):
            surface.set_at((x, 0), color)
        pygame.image.save(surface, str(png_path))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=4, pixels_tall=1))

        sprite_text = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert sprite_text is not None
        assert _drawn_colors(sprite_text=sprite_text) == [
            (255, 0, 255, 255),
            TRANSPARENCY_KEY_COLOR,
            (200, 10, 10, 255),
            (10, 200, 10, 128),
        ]
        assert tomllib.loads(sprite_text)['sprite']['pixels'][1] == '█'

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error converting PNG to bitmappy format'
    )
    def test_unreadable_png_returns_none(self, tmp_path):
        """A file that pygame cannot load converts to nothing."""
        broken_png = tmp_path / 'broken.png'
        broken_png.write_bytes(b'\x00\x01')

        assert FileIOManager(StandInEditor()).convert_png_to_bitmappy(str(broken_png)) is None


class TestValidateTomlContent:
    """Test _validate_toml_content."""

    @pytest.mark.parametrize('line_end', ['\r\n', '\r'], ids=['crlf', 'lone-cr'])
    def test_content_with_any_line_end_passes(self, line_end):
        """Converted text with CRLF or lone-CR line ends validates as with LF."""
        FileIOManager(StandInEditor())._validate_toml_content(
            CONVERTED_TOML.replace('\n', line_end)
        )

    def test_valid_content_passes(self):
        """Text with sprite, colors and a color definition validates."""
        FileIOManager(StandInEditor())._validate_toml_content(CONVERTED_TOML)

    @pytest.mark.parametrize(
        ('content', 'message'),
        [
            pytest.param(
                '[colors]\n[colors."#"]\n',
                'no \\[sprite\\] section',
                marks=pytest.mark.expected_log(
                    'ERROR', 'game.tools.bitmappy.file_io', 'TOML file missing [sprite] section'
                ),
            ),
            pytest.param(
                '[sprite]\n',
                'no \\[colors\\] section',
                marks=pytest.mark.expected_log(
                    'ERROR', 'game.tools.bitmappy.file_io', 'TOML file missing [colors] section'
                ),
            ),
            pytest.param(
                '[sprite]\n[colors]\n',
                'no color definitions',
                marks=pytest.mark.expected_log(
                    'ERROR', 'game.tools.bitmappy.file_io', 'TOML file has no color definitions'
                ),
            ),
        ],
    )
    def test_incomplete_content_raises_value_error(self, content, message):
        """Missing sections or color definitions are rejected."""
        with pytest.raises(ValueError, match=message):
            FileIOManager(StandInEditor())._validate_toml_content(content)


class TestLoadDroppedFile:
    """Test loading a dropped sprite file or picture into the canvas."""

    def test_the_drop_leaves_the_pixels_to_the_canvas_load(self, restore_onion_skinning):
        """The canvas's load sets its pixel list up (the real editor's tests read it): not the drop.

        The drop used to copy the first frame into the canvas and the mini view, and to redraw
        again, which the load had done.
        """
        canvas_sprite = StandInCanvas()
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_dropped_file('sprite.toml')

        assert canvas_sprite.loaded_paths == ['sprite.toml']
        assert canvas_sprite.pixels == []
        assert canvas_sprite.border_updates == 1
        assert canvas_sprite.redraw_count == 1

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.file_io',
        'Could not find canvas sprite to load the dropped file',
    )
    def test_no_canvas_sprite_loads_nothing(self):
        """An editor still being built, with no canvas, loads nothing."""
        editor = StandInEditor()

        FileIOManager(editor)._load_dropped_file('sprite.toml')

    def test_a_load_the_canvas_refuses_goes_no_further(self, restore_onion_skinning):
        """The canvas has shown why: the pixels, the border and redraws stay.

        bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md: the first frame of the
        sprite the canvas kept was copied into its pixel list, also when another was shown.
        """

        class RefusingCanvas(StandInCanvas):
            def on_load_file_event(
                self, event: events.HashableEvent | str, *, read_sprite=None
            ) -> bool:
                self.loaded_paths.append(str(event))
                return False

        canvas_sprite = RefusingCanvas()
        canvas_sprite.pixels = [(1, 2, 3, 255), (4, 5, 6, 255)]

        FileIOManager(StandInEditor(canvas=canvas_sprite))._load_dropped_file('refused.toml')

        assert canvas_sprite.loaded_paths == ['refused.toml']
        assert canvas_sprite.pixels == [(1, 2, 3, 255), (4, 5, 6, 255)]
        assert (canvas_sprite.border_updates, canvas_sprite.redraw_count) == (0, 0)
        # The canvas reported it itself: the drop does not report it again
        assert canvas_sprite.reported_failures == []

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error loading dropped file into editor'
    )
    def test_load_error_is_logged_not_raised(self, caplog):
        """An error inside the canvas load is caught and logged."""

        class BrokenCanvas(StandInCanvas):
            def on_load_file_event(
                self, event: events.HashableEvent | str, *, read_sprite=None
            ) -> bool:
                msg = 'cannot read'
                raise OSError(msg)

        canvas_sprite = BrokenCanvas()
        editor = StandInEditor(canvas=canvas_sprite)

        with caplog.at_level(logging.ERROR, logger='game.tools.bitmappy.file_io'):
            FileIOManager(editor)._load_dropped_file('picture.png')

        assert any('Error loading dropped file' in message for message in caplog.messages)
        # Shown to the player too, under the file they dropped (review sibling sweep of
        # bugs/2026-12-13-browser-failed-file-open-is-silent.md)
        ((file_name, error),) = canvas_sprite.reported_failures
        assert file_name == 'picture.png'
        assert str(error) == 'cannot read'

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error reading dropped file for the editor'
    )
    def test_a_read_error_is_logged_shown_and_answers_nothing(self):
        """The check before the question: an error the canvas does not catch is shown as a load's.

        The canvas shows its own load errors; any other (a stand-in canvas here) is logged and
        shown under the file's name, and the drop goes no further (no question, no load).
        """

        class BrokenReader(StandInCanvas):
            def read_file_for_loading(self, event: events.HashableEvent | str):
                msg = 'cannot read'
                raise OSError(msg)

        canvas_sprite = BrokenReader()
        editor = StandInEditor(canvas=canvas_sprite)

        read = FileIOManager(editor)._read_dropped_file(canvas_sprite, 'picture.png')

        assert read is None
        ((file_name, error),) = canvas_sprite.reported_failures
        assert (file_name, str(error)) == ('picture.png', 'cannot read')
        assert canvas_sprite.loaded_paths == []


class TestAFailedDropIsShownInTheRealEditor:
    """A dropped file that cannot be loaded is shown to the player in the debug text.

    It used to be logged only: the player dropped a file and saw nothing happen (sibling sweep of
    bugs/2026-12-13-browser-failed-file-open-is-silent.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error converting PNG to bitmappy format'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    def test_a_png_that_is_not_an_image_is_shown_and_the_drawing_kept(self, tmp_path):
        """The debug text names the error and the file; the canvas keeps its sprite."""
        broken_png = tmp_path / 'broken.png'
        broken_png.write_text('not a png', encoding='utf-8')
        with running_editor_with_posted_input(RunningEditor) as editor:
            sprite_before = editor.scene.canvas.animated_sprite

            editor.drop_file_at(broken_png, position=editor.scene.canvas.rect.center)

            # The text box wraps long lines: compare the words
            assert ' '.join(editor.scene.debug_text.text.split()) == (
                f'Error loading sprite: Failed to convert PNG to bitmappy format ({broken_png})'
            )
            assert editor.scene.canvas.animated_sprite is sprite_before


# A sprite file the loader reads: one 1x1 frame
_READABLE_SPRITE_TEXT = (
    '[sprite]\nname = "x"\npixels = """\n#\n"""\n\n[colors."#"]\nred = 9\ngreen = 9\nblue = 9\n'
)
# Sprite files the canvas refuses, by why
REFUSED_SPRITE_FILES = {
    'unreadable toml': b'[sprite\nname = ',
    'not text': b'\xff\xfe\x00\x81',
    'unknown format version': (
        '[glitchygames]\nkind = "sprite"\nversion = 99\n\n' + _READABLE_SPRITE_TEXT
    ).encode(),
    'no pixels': (
        b'[sprite]\nname = "x"\npixels = ""\n\n[colors."#"]\nred = 9\ngreen = 9\nblue = 9\n'
    ),
    'blank frame': (
        b'[sprite]\nname = "x"\n\n[[animation]]\nnamespace = "a"\nframe_interval = 0.5\n'
        b'loop = false\n\n[[animation.frame]]\nnamespace = "a"\nframe_index = 0\npixels = ""\n\n'
        b'[colors."#"]\nred = 9\ngreen = 9\nblue = 9\n'
    ),
}
# Sprites too large for the canvas area (the New dialog refuses such sizes), by shape: one very
# wide, one large each way
_SPRITE_COLORS = '[colors."#"]\nred = 9\ngreen = 9\nblue = 9\n'
REFUSED_SPRITE_FILES['too wide for the canvas area'] = (
    '[sprite]\nname = "x"\npixels = """\n' + '#' * 40000 + '\n"""\n\n' + _SPRITE_COLORS
).encode()
REFUSED_SPRITE_FILES['large each way'] = (
    '[sprite]\nname = "x"\npixels = """\n' + ('#' * 512 + '\n') * 512 + '"""\n\n' + _SPRITE_COLORS
).encode()
# Pictures nothing can read, by why
REFUSED_PICTURES = {
    'png that is not an image': b'not a png',
    'empty png': b'',
    'png cut off in its header': b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00',
}

# The paint the invariant's editor holds: a step kept, and a step undone (so one to redo)
PAINTED = (200, 0, 0)
PAINTED_THEN_UNDONE = (0, 0, 200)

# What each way logs for a refused sprite file and for a refused picture
_CANVAS_REFUSES = (
    'ERROR',
    'game.tools.bitmappy',
    'Error in on_load_file_event for animated sprite',
)
_CONVERSION_FAILS = (
    'ERROR',
    'game.tools.bitmappy.file_io',
    'Error converting PNG to bitmappy format',
)
_STRIP_CONVERSION_FAILS = (
    'ERROR',
    'game.tools.bitmappy',
    'FilmStripSprite: Failed to convert image',
)


def _drop_on_the_canvas(editor: UndoingEditor, path: Path) -> str:
    """Drop the file on the canvas.

    Returns:
        str: The file as the player named it: a drop names its whole path.

    """
    editor.drop_file_at(path, position=editor.scene.canvas.rect.center)
    return str(path)


def _drop_on_a_frame(editor: UndoingEditor, path: Path) -> str:
    """Drop the file on the first frame's thumbnail (a picture replaces that frame).

    Returns:
        str: The file as the player named it: a drop names its whole path.

    """
    editor.drop_file_at(path, position=editor.frame_position(animation='strip_1', frame=0))
    return str(path)


def _drop_on_the_film_strip(editor: UndoingEditor, path: Path) -> str:
    """Drop the file on the film strip off its frames (a picture becomes a new frame).

    Returns:
        str: The file as the player named it: a drop names its whole path.

    """
    editor.drop_file_at(path, position=editor.strip_position_off_the_frames('strip_1'))
    return str(path)


def _click_the_menu_item(editor: UndoingEditor, name: str) -> None:
    """Click a File menu item (New, Load, Save) where it shows, as the player does."""
    from glitchygames.ui.menus import MenuItem

    item = next(
        sprite
        for sprite in editor.scene.all_sprites
        if isinstance(sprite, MenuItem) and sprite.name == name
    )
    editor.click(item.rect.center)


def _open_with_the_load_dialog(editor: UndoingEditor, path: Path) -> str:
    """File > Load: click the menu item, type the file's bare name, click its confirm button.

    Each key and click is posted as the player's input and delivered by the engine's frame. The
    player types the name relative to the working folder, which must be the file's own: an
    absolute temporary path holds the test worker's number, so the drawn frames would differ
    from run to run (bugs/2026-12-13-drawn-file-names-show-the-test-worker.md).

    Returns:
        str: The file as the player named it: the bare name typed.

    Raises:
        ValueError: The working folder is not the file's folder.

    """
    if Path.cwd().resolve() != path.parent.resolve():
        message = f'type {path.name} from its own folder: chdir to {path.parent} first'
        raise ValueError(message)
    typed = path.name
    from glitchygames.ui.dialogs import LoadDialogScene

    _click_the_menu_item(editor, 'Load')
    dialog_scene = editor.manager.active_scene
    assert isinstance(dialog_scene, LoadDialogScene)
    # The dialog may open holding text: clear it first, as the player does
    for _ in dialog_scene.dialog.input_box.text:
        editor.press_key(pygame.K_BACKSPACE)
    for character in typed:
        for event_type in (pygame.KEYDOWN, pygame.KEYUP):
            editor.run_frame(
                pygame.event.Event(
                    event_type, key=ord(character), mod=0, unicode=character, scancode=0
                )
            )
    assert dialog_scene.dialog.input_box.text == typed
    editor.click(dialog_scene.dialog.confirm_button.rect.center)
    # Over unsaved changes the editor asks next (the replace prompt: the caller answers it)
    assert editor.manager.active_scene is editor.scene or isinstance(
        editor.manager.active_scene, ConfirmationDialogScene
    )
    editor.settle()
    return typed


class _BrowserFilePicker:
    """Stands in for a browser's user files (glitchygames/user_files.py's UserFiles contract).

    Load asks it for a file; the player's pick comes back later, between frames, through the
    ``on_opened`` callback Load handed over, as the browser's picker answers.
    """

    def __init__(self) -> None:
        """Start with no request."""
        self.open_requests: list[
            tuple[tuple[str, ...], Callable[[Path], None], Callable[[str, Exception], None]]
        ] = []

    def open_file(
        self,
        *,
        accepted_extensions: Sequence[str],
        on_opened: Callable[[Path], None],
        on_failed: Callable[[str, Exception], None],
    ) -> None:
        """Note Load's request; the pick is answered later."""
        self.open_requests.append((tuple(accepted_extensions), on_opened, on_failed))

    def save_file(self, *, path: Path) -> None:
        """Refuse: these tests save nothing through the browser.

        Raises:
            AssertionError: Always.

        """
        raise AssertionError(path)


def _open_from_the_browser(editor: UndoingEditor, path: Path) -> str:
    """File > Load in a browser: click the menu item, then the picker hands the file over.

    The click is posted as the player's input; the picker's answer is its own callback, called
    between frames as the browser calls it.

    Returns:
        str: The file as the player named it: the picker hands over its whole path.

    """
    from glitchygames.user_files import install_user_files, installed_user_files

    picker = _BrowserFilePicker()
    installed_before = installed_user_files()
    install_user_files(user_files=picker)
    try:
        _click_the_menu_item(editor, 'Load')
        ((_extensions, on_opened, _on_failed),) = picker.open_requests
        on_opened(path)
    finally:
        # Whatever was installed before comes back (None, the desktop's way, in these tests)
        install_user_files(user_files=installed_before)
    editor.settle()
    return str(path)


def _refused_file_cases():
    """Every way a file reaches the canvas, with every kind of file it refuses there.

    A film strip takes only pictures: a sprite file dropped on it goes nowhere.

    Yields:
        pytest.param: (way in, file name, content), with the records that way logs.

    """
    sprite_file_ways = {
        'canvas drop': (_drop_on_the_canvas, [_CANVAS_REFUSES]),
        'load dialog': (_open_with_the_load_dialog, [_CANVAS_REFUSES]),
        'browser open': (_open_from_the_browser, [_CANVAS_REFUSES]),
    }
    picture_ways = {
        'canvas drop': (_drop_on_the_canvas, [_CONVERSION_FAILS, _CANVAS_REFUSES]),
        'load dialog': (_open_with_the_load_dialog, [_CONVERSION_FAILS, _CANVAS_REFUSES]),
        'browser open': (_open_from_the_browser, [_CONVERSION_FAILS, _CANVAS_REFUSES]),
        'frame drop': (_drop_on_a_frame, [_STRIP_CONVERSION_FAILS]),
        'film strip drop': (_drop_on_the_film_strip, [_STRIP_CONVERSION_FAILS]),
    }
    for files, ways, file_name in (
        (REFUSED_SPRITE_FILES, sprite_file_ways, 'refused.toml'),
        (REFUSED_PICTURES, picture_ways, 'refused.png'),
    ):
        for way_name, (way, records) in ways.items():
            marks = list(starmap(pytest.mark.expected_log, records))
            for kind, content in files.items():
                yield pytest.param(way, file_name, content, id=f'{way_name}-{kind}', marks=marks)


def _shown_frame_pixels(editor: RunningEditor) -> list[tuple[int, ...]]:
    """The pixels of the frame the editor shows on its canvas, as the canvas holds them (RGBA).

    Returns:
        list[tuple[int, ...]]: The frame's pixels, row by row (a frame read from an opaque file
        holds RGB: its alpha is 255).

    """
    canvas = editor.scene.canvas
    frame = canvas.animated_sprite.animations[canvas.current_animation][canvas.current_frame]
    return [(*pixel, 255) if len(pixel) == 3 else tuple(pixel) for pixel in frame.get_pixel_data()]


def _what_the_editor_holds(editor: UndoingEditor, *, saved: Path) -> dict[str, object]:
    """Everything a refused file must leave as it was.

    Returns:
        dict[str, object]: Each by name: the sprite, what Save writes, the undo and redo
        history (its steps themselves and their order), the canvas's own pixel list (an AI
        request reads it), the picture on the screen, the frame shown, whether a quit would ask
        and the AI conversation (copied, so a change made in place shows).

    """
    scene = editor.scene
    canvas = scene.canvas
    undo_redo = scene.undo_redo_manager
    unsaved_changes = scene.has_unsaved_changes()
    canvas.on_save_file_event(str(saved))
    return {
        'sprite': canvas.animated_sprite,
        'saved file': saved.read_bytes(),
        'undo and redo history': (
            list(undo_redo.undo_stack),
            list(undo_redo.redo_stack),
            {frame: list(steps) for frame, steps in undo_redo.frame_undo_stacks.items()},
            {frame: list(steps) for frame, steps in undo_redo.frame_redo_stacks.items()},
            list(undo_redo.undo_timeline),
            list(undo_redo.redo_timeline),
        ),
        'pixel list': list(canvas.pixels),
        'picture': editor.canvas_screen_digest(),
        'frame shown': (scene.selected_animation, scene.selected_frame),
        'unsaved changes': unsaved_changes,
        'ai conversation': copy.deepcopy(scene._ai_integration.last_conversation_history),
    }


class TestARefusedFileChangesNothing:
    """A file the editor refuses, whichever way it comes in, changes nothing, and says why.

    A refused file dropped on the canvas went on as if it had loaded: the first frame of the
    canvas's sprite was copied into the canvas's pixel list, which an AI request reads for the
    frame shown (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('way', 'file_name', 'content'), list(_refused_file_cases()))
    def test_the_editor_holds_what_it_held_and_the_user_is_told(
        self, way, file_name, content, tmp_path, monkeypatch
    ):
        """A painted second frame is shown; the refused file leaves all of it, and is named.

        Its history has a step to undo and one to redo, and both still work afterwards.
        """
        refused = tmp_path / file_name
        refused.write_bytes(content)
        saved = tmp_path / 'saved.toml'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            editor.scene.canvas.on_save_file_event(str(saved))
            # What the file holds is what the editor has saved: nothing to ask about
            editor.scene.remember_content_as_saved()
            editor.scene.load_opened_file(saved)
            editor.settle()
            editor.click_frame(animation='strip_1', frame=1)
            editor.paint(x=3, y=3, color=PAINTED)
            editor.paint(x=4, y=4, color=PAINTED_THEN_UNDONE)
            editor.press_with_control(pygame.K_z)
            editor.scene._ai_integration.last_conversation_history = [
                {'role': 'user', 'content': 'a red ball'}
            ]
            before = _what_the_editor_holds(editor, saved=saved)
            if way is _open_with_the_load_dialog:
                # The player types the bare name in the file's own folder (the way's docstring)
                monkeypatch.chdir(tmp_path)

            pointer = editor.mouse_position
            named = way(editor, refused)
            if isinstance(editor.manager.active_scene, ConfirmationDialogScene):
                # A load over unsaved changes asks first (the prompt's own tests are in
                # test_bitmappy_replace_prompt.py): let it go ahead; the canvas refuses the file
                editor.discard_changes_if_asked()
                # The prompt took the pointer's motion off the canvas (a drop moves it over the
                # canvas and back): the player's hand moves off again, as the other ways leave it
                editor.run_frame(editor.motion_to(pointer))
                editor.settle()

            after = _what_the_editor_holds(editor, saved=saved)
            shown = ' '.join(editor.scene.debug_text.text.split())
            assert after == before
            # The pixel list is the frame shown, as every edit and AI request takes it to be
            assert after['pixel list'] == _shown_frame_pixels(editor)
            # The history still works on the sprite: redo, then undo both steps
            editor.press_with_control(pygame.K_y)
            assert editor.pixel_at(x=4, y=4) == PAINTED_THEN_UNDONE
            editor.press_with_control(pygame.K_z)
            editor.press_with_control(pygame.K_z)
            assert editor.pixel_at(x=3, y=3) != PAINTED
        assert shown.startswith('Error loading sprite: ')
        # The file as the player named it: its whole path, or the bare name typed in Load
        assert shown.endswith(f'({named})')

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('file_name', 'content'),
        [
            *(
                pytest.param(
                    'refused.toml',
                    content,
                    id=kind,
                    marks=pytest.mark.expected_log(*_CANVAS_REFUSES),
                )
                for kind, content in REFUSED_SPRITE_FILES.items()
            ),
            *(
                pytest.param(
                    'refused.png',
                    content,
                    id=kind,
                    marks=[
                        pytest.mark.expected_log(*_CONVERSION_FAILS),
                        pytest.mark.expected_log(*_CANVAS_REFUSES),
                    ],
                )
                for kind, content in REFUSED_PICTURES.items()
            ),
        ],
    )
    def test_a_refused_file_at_start_leaves_the_start_canvas(self, file_name, content, tmp_path):
        """--file naming a refused file: the editor starts as it does with no file, and says why."""
        refused = tmp_path / file_name
        refused.write_bytes(content)
        saved = tmp_path / 'saved.toml'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            without_a_file = _what_the_editor_holds(editor, saved=saved)
        with running_editor_with_posted_input(
            UndoingEditor, extra_arguments=['--file', str(refused)]
        ) as editor:
            editor.settle()
            with_the_refused_file = _what_the_editor_holds(editor, saved=saved)
            shown = ' '.join(editor.scene.debug_text.text.split())

        # Each run has its own sprite: every other thing is the same
        del without_a_file['sprite'], with_the_refused_file['sprite']
        assert with_the_refused_file == without_a_file
        assert shown.startswith('Error loading sprite: ')
        assert shown.endswith(f'({refused})')

    @pytest.mark.draws_frames
    def test_a_dropped_file_that_loads_shows_its_frame_in_the_pixel_list(self, tmp_path, mocker):
        """The other side: a file that loads is the canvas's sprite, its pixel list its frame.

        And the canvas says it loaded: a load that answered False even when it worked would
        leave a good drop half done.
        """
        dropped = tmp_path / 'dropped.toml'
        dropped.write_text(_READABLE_SPRITE_TEXT, encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            loads = mocker.spy(type(editor.scene.canvas), 'on_load_file_event')

            _drop_on_the_canvas(editor, dropped)

            assert loads.call_count == 1
            assert loads.spy_return is True
            canvas = editor.scene.canvas
            assert canvas.animated_sprite.name == 'x'
            assert list(canvas.pixels) == _shown_frame_pixels(editor) == [(9, 9, 9, 255)]


def _watch_the_pixel_list_writers(editor: RunningEditor, mocker) -> list[str]:
    """Note the file of every line that assigns the canvas's pixel list from now on.

    Returns:
        list[str]: The files, one per assignment, filled as the editor runs.

    """
    canvas_class = type(editor.scene.canvas)
    writers: list[str] = []

    def note_pixel_writers(canvas, name, value):
        if name == 'pixels':
            # The frame that assigns, not the callers above it
            writers.append(inspect.stack()[1].filename)
        object.__setattr__(canvas, name, value)

    mocker.patch.object(canvas_class, '__setattr__', note_pixel_writers)
    return writers


class TestAGoodDropIsLoadedOnceByTheCanvas:
    """The canvas's load sets its pixel list up; the drop does not do it again.

    After a good drop ``FileIOManager`` copied the first animation's first frame into the pixel
    list and redrew, the same as the load had left them (and, were there a mini view, its pixels
    too): one load did it twice
    (bugs/2026-12-28-bitmappy-drop-path-follow-ups.md).
    """

    @pytest.mark.draws_frames
    def test_the_drop_writes_no_pixels_itself(self, tmp_path, mocker):
        """Every write to the canvas's pixel list during a drop comes from the canvas's own code."""
        dropped = tmp_path / 'dropped.toml'
        dropped.write_text(_READABLE_SPRITE_TEXT, encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            writers = _watch_the_pixel_list_writers(editor, mocker)

            _drop_on_the_canvas(editor, dropped)

            assert writers  # the canvas's own load wrote the pixel list
            assert not [name for name in writers if Path(name).name == 'file_io.py']
            assert (
                list(editor.scene.canvas.pixels) == _shown_frame_pixels(editor) == [(9, 9, 9, 255)]
            )

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(*_CANVAS_REFUSES)
    def test_a_sprite_with_an_animation_but_no_frames_is_refused_and_writes_no_pixels(
        self, tmp_path, mocker
    ):
        """An animation whose only frame has no pixels: the editor's read refuses, nothing writes.

        The editor reads a dropped file before it asks about unsaved changes
        (bugs/2026-12-28-bitmappy-replaced-unsaved-work-without-asking.md), so the canvas's read
        refuses it and its load never runs; the canvas keeps its sprite and pixel list, and the
        drop writes no pixels of its own, before or after (it used to copy the first frame of the
        kept sprite).
        """
        dropped = tmp_path / 'no_frames.toml'
        dropped.write_bytes(REFUSED_SPRITE_FILES['blank frame'])
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            reads = mocker.spy(type(editor.scene.canvas), 'read_file_for_loading')
            loads = mocker.spy(type(editor.scene.canvas), 'on_load_file_event')
            writers = _watch_the_pixel_list_writers(editor, mocker)
            sprite_before = editor.scene.canvas.animated_sprite
            pixels_before = list(editor.scene.canvas.pixels)

            _drop_on_the_canvas(editor, dropped)

            assert reads.spy_return is None
            loads.assert_not_called()
            assert editor.scene.canvas.animated_sprite is sprite_before
            assert list(editor.scene.canvas.pixels) == pixels_before
            assert writers == []


def _sprite_file_of_size(path: Path, *, width: int, height: int) -> Path:
    """Write a sprite file of one frame, width x height pixels, all one color.

    Returns:
        Path: The file.

    """
    rows = '\n'.join('#' * width for _ in range(height))
    path.write_text(
        f'[sprite]\nname = "x"\npixels = """\n{rows}\n"""\n\n{_SPRITE_COLORS}', encoding='utf-8'
    )
    return path


def _type_in_the_dialog(editor: UndoingEditor, text: str) -> None:
    """Type text into the dialog's input box, a key at a time, as the player does."""
    for character in text:
        key = ord(character)
        for event_type in (pygame.KEYDOWN, pygame.KEYUP):
            editor.run_frame(
                pygame.event.Event(event_type, key=key, mod=0, unicode=character, scancode=0)
            )


def _make_a_new_canvas_with_the_dialog(editor: UndoingEditor, size: str) -> None:
    """File > New: click the menu item, type the size, click Create (refused: kept)."""
    new_item = next(
        sprite
        for sprite in editor.scene.all_sprites
        if isinstance(sprite, MenuItem) and sprite.name == 'New'
    )
    editor.click(new_item.rect.center)
    dialog_scene = editor.manager.active_scene
    assert isinstance(dialog_scene, NewCanvasDialogScene)
    # The click that opened the dialog left its text box holding the keys
    for _ in dialog_scene.dialog.input_box.text:
        editor.press_key(pygame.K_BACKSPACE)
    _type_in_the_dialog(editor, size)
    assert dialog_scene.dialog.input_box.text == size
    editor.click(dialog_scene.dialog.confirm_button.rect.center)
    # Over unsaved changes the editor asks next (the replace prompt: the caller answers it)
    assert editor.manager.active_scene is editor.scene or isinstance(
        editor.manager.active_scene, ConfirmationDialogScene
    )


class TestTheCanvasAreaLimit:
    """A load and the New dialog refuse the same sizes: the ones too large for the canvas area.

    The two used to compute it differently, and a load refused nothing
    (bugs/2026-12-17-a-load-did-not-refuse-a-sprite-too-large-for-the-canvas-area.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(*_CANVAS_REFUSES, count=2)
    def test_the_largest_size_that_fits_loads_and_one_more_is_refused(self, tmp_path):
        """Widest (350) and tallest (the area's height) load; one more of either is refused."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            scene = editor.scene
            tallest = available_canvas_height(screen_height=scene.screen_height)
            for width, height, loads in (
                (CANVAS_AREA_MAXIMUM_WIDTH, 1, True),
                (CANVAS_AREA_MAXIMUM_WIDTH + 1, 1, False),
                (1, tallest, True),
                (1, tallest + 1, False),
            ):
                before = scene.canvas.animated_sprite
                file = _sprite_file_of_size(tmp_path / 'size.toml', width=width, height=height)

                _drop_on_the_canvas(editor, file)

                canvas = scene.canvas
                if loads:
                    assert (canvas.pixels_across, canvas.pixels_tall) == (width, height)
                    assert canvas.pixel_width >= 1
                    assert canvas.rect.bottom <= scene.screen_height
                    # What the player sees: the sprite's color at the canvas's corner and its last
                    # pixel, both on the window
                    assert editor.canvas_screen_rgb(x=0, y=0) == (9, 9, 9)
                    assert editor.canvas_screen_rgb(
                        x=canvas.rect.width - 1, y=canvas.rect.height - 1
                    ) == (9, 9, 9)
                else:
                    assert canvas.animated_sprite is before
                    assert 'too large to fit' in scene.debug_text.text

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(*_CANVAS_REFUSES, count=5)
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', 'too large to fit the canvas area', count=5
    )
    def test_a_load_refuses_exactly_the_sizes_the_new_dialog_refuses(self, tmp_path):
        """The invariant: for every size, the New dialog takes it if and only if a load does.

        The sizes straddle each edge: 320 and 330 wide (the old load rule's own edge was 320
        each way, the New dialog's is 350 wide), 128 each way, and a 40000 wide one.
        """
        sizes = [(8, 8), (330, 4), (320, 330), (351, 2), (128, 128), (300, 300), (512, 512)]
        sizes += [(40000, 1), (1, 40000), (350, 1), (2, 600)]
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            scene = editor.scene
            for width, height in sizes:
                _make_a_new_canvas_with_the_dialog(editor, f'{width}x{height}')
                new_took_it = (scene.canvas.pixels_across, scene.canvas.pixels_tall) == (
                    width,
                    height,
                )
                _make_a_new_canvas_with_the_dialog(editor, '5x5')
                file = _sprite_file_of_size(tmp_path / 'size.toml', width=width, height=height)

                _drop_on_the_canvas(editor, file)

                load_took_it = (scene.canvas.pixels_across, scene.canvas.pixels_tall) == (
                    width,
                    height,
                )
                assert load_took_it == new_took_it, f'{width}x{height}'
                if load_took_it:
                    # Whatever is taken is drawn at 1 screen pixel per pixel or more, inside the
                    # window
                    assert scene.canvas.pixel_width >= 1
                    assert scene.canvas.rect.right <= scene.screen_width
                    assert scene.canvas.rect.bottom <= scene.screen_height

    @pytest.mark.draws_frames
    def test_a_large_sprite_that_fits_only_at_one_pixel_is_not_forced_past_the_area(self, tmp_path):
        """128 or more each way is drawn at 2 pixels when 2 fits the area, else at 1.

        The widest size the New rule accepts, where the area's height allows it, would be drawn
        700 screen pixels tall at 2: it was taken and drawn off the window.
        """
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            scene = editor.scene
            size = CANVAS_AREA_MAXIMUM_WIDTH
            file = _sprite_file_of_size(tmp_path / 'size.toml', width=size, height=size)
            assert size >= LARGE_SPRITE_DIMENSION
            assert size <= available_canvas_height(screen_height=scene.screen_height)

            scene.load_named_file(str(file))
            editor.settle()

            canvas = scene.canvas
            assert (canvas.pixels_across, canvas.pixels_tall) == (size, size)
            assert canvas.pixel_width == 1
            assert canvas.rect.bottom <= scene.screen_height

    @pytest.mark.draws_frames
    def test_checking_a_loaded_sprite_with_no_screen_says_so(self, mocker):
        """The size check needs the screen: none is an error naming it, as resizing says."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            canvas = editor.scene.canvas
            mocker.patch('bitmappy.animated_canvas.display_surface', return_value=None)

            with pytest.raises(RuntimeError, match='Bitmappy has no screen'):
                canvas._refuse_a_sprite_too_large_for_the_canvas_area(canvas.animated_sprite)
            # The editor's closing frames draw on the screen again
            mocker.stopall()
            editor.settle()


# A picture opened in the real editor writes nothing beside it: see the bug record
# bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md

PICTURE_COLOR = (40, 120, 200)
# A sprite of the picture's name that the player drew by hand, beside the picture
HAND_DRAWN_SPRITE = '# Drawn by hand: no conversion may replace it\n' + CONVERTED_TOML


class PlayerDrivenEditor(UndoingEditor):
    """The running editor driven as a player drives it: the hand moves to each click and drop.

    Every event goes through ``RunningEditor.run_frame``: posted with ``post_input_event``,
    delivered in the engine's frame and checked as delivered; the frame's input snapshot follows
    the posted events (``running_editor_with_posted_input``), so a drop reads the mouse position
    the posted motion left, as on the desktop.
    """

    def drop(self, path: Path, *, position: tuple[int, int]) -> None:
        """Drop a file with the mouse at a screen position, then settle."""
        self.move_mouse(position)
        self.run_frame(pygame.event.Event(pygame.DROPFILE, file=str(path)))
        self.settle()

    def click(self, position: tuple[int, int]) -> None:
        """Move the mouse to a screen position, click the left button there, then settle."""
        self.move_mouse(position)
        super().click(position)

    def click_menu(self, name: str) -> None:
        """Click the menu bar's item of that name (New, Save, Load)."""
        (item,) = [
            sprite
            for sprite in self.scene.all_sprites
            if isinstance(sprite, MenuItem) and sprite.name == name
        ]
        self.click(item.rect.center)

    def type_text(self, text: str) -> None:
        """Type the text, one key press per character, in one frame."""
        self.run_frame(
            *(
                pygame.event.Event(
                    event_type, key=ord(character), mod=0, unicode=character, scancode=0
                )
                for character in text
                for event_type in (pygame.KEYDOWN, pygame.KEYUP)
            )
        )


@contextlib.contextmanager
def player_driven_editor(*, extra_arguments: Sequence[str] = ()) -> Generator[PlayerDrivenEditor]:
    """Run the real editor, driven through the engine's input path, and stop it afterwards.

    Args:
        extra_arguments: More command-line arguments for the editor (``--file PATH``).

    Yields:
        The running editor, settled.

    """
    with running_editor_with_posted_input(
        PlayerDrivenEditor, extra_arguments=extra_arguments
    ) as editor:
        editor.settle()
        yield editor


class BrowserUserFiles:
    """Stands in for a browser's user files: keeps what the editor asks the player for."""

    def __init__(self) -> None:
        """Start with no request."""
        self.open_requests: list[Callable[[Path], None]] = []

    def open_file(
        self,
        *,
        accepted_extensions: Sequence[str],
        on_opened: Callable[[Path], None],
        on_failed: Callable[[str, Exception], None],
    ) -> None:
        """Keep the request: the page answers it between frames."""
        self.open_requests.append(on_opened)

    def save_file(self, *, path: Path) -> None:
        """Nothing in these tests saves.

        Raises:
            AssertionError: Always, naming the file a save would have handed over.

        """
        raise AssertionError(path)


def _drop_the_picture_on_the_canvas(editor: PlayerDrivenEditor, picture: Path) -> None:
    """Drop the picture on the canvas."""
    editor.drop(picture, position=required(editor.scene.canvas.rect, what='the canvas').center)


def _type_in_the_load_dialog(editor: PlayerDrivenEditor, picture: Path) -> None:
    """Choose Load in the menu, type the picture's name and press Enter.

    The name alone, as the working folder is the picture's (``picture_beside_a_sprite``): the
    dialog shows what is typed, and a test folder's path differs from run to run, so the frames
    of the two drivers' runs would differ.
    """
    editor.click_menu('Load')
    assert isinstance(editor.manager.active_scene, LoadDialogScene)
    editor.type_text(picture.name)
    editor.press_and_settle(pygame.K_RETURN)
    assert editor.manager.active_scene is editor.scene


def _choose_in_the_browsers_picker(editor: PlayerDrivenEditor, picture: Path) -> None:
    """Choose Load in the menu of the browser's page; the page hands over its copy of the file.

    The page's picker offers sprite files, but a player can still choose any file; its copy in
    the page's file system is what the editor gets (here the picture itself).
    """
    user_files = BrowserUserFiles()
    install_user_files(user_files=user_files)
    editor.click_menu('Load')
    (on_opened,) = user_files.open_requests
    # The page calls it between frames, as it does once the browser has read the chosen file
    on_opened(picture)
    editor.settle()


def _named_with_the_file_option(editor: PlayerDrivenEditor, picture: Path) -> None:
    """Nothing to do: the editor opened the picture as it started (``--file``)."""


# Every way a picture reaches the canvas as the sprite to edit
WAYS_IN = {
    'dropped on the canvas': _drop_the_picture_on_the_canvas,
    'the Load dialog': _type_in_the_load_dialog,
    "the browser's file picker": _choose_in_the_browsers_picker,
    'the --file option': _named_with_the_file_option,
}


def _named(*, way: str, picture: Path) -> str:
    """The picture as the player named it that way: the Load dialog is given the name alone.

    Returns:
        str: The name or path.

    """
    return picture.name if way == 'the Load dialog' else str(picture)


@contextlib.contextmanager
def _editor_with_the_picture_opened(*, way: str, picture: Path) -> Generator[PlayerDrivenEditor]:
    """Run the real editor and open the picture the given way.

    Yields:
        The running editor, after the picture was opened.

    """
    extra_arguments = ['--file', str(picture)] if way == 'the --file option' else []
    with player_driven_editor(extra_arguments=extra_arguments) as editor:
        WAYS_IN[way](editor, picture)
        yield editor


@pytest.fixture
def picture_beside_a_sprite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A one-color picture the canvas's size, beside a hand-drawn sprite of the same name.

    The working folder is the picture's, so the Load dialog can be given its name alone.

    Returns:
        Path: The picture, ``pictures/hero.png``; ``pictures/hero.toml`` is the sprite.

    """
    folder = tmp_path / 'pictures'
    folder.mkdir()
    monkeypatch.chdir(folder)
    # Exact bytes, not text mode: the checks compare the file byte for byte with these, and
    # text mode would write CRLF on Windows.
    (folder / 'hero.toml').write_bytes(HAND_DRAWN_SPRITE.encode('utf-8'))
    return _write_png(path=folder / 'hero.png', size=(32, 32), fill=PICTURE_COLOR)


@pytest.fixture
def temporary_folder(tmp_path: Path, mocker) -> Path:
    """The folder Python's temporary files go to for the test, so what is left there is seen.

    Returns:
        Path: The folder, empty.

    """
    folder = tmp_path / 'temporary'
    folder.mkdir()
    mocker.patch.object(tempfile, 'tempdir', str(folder))
    return folder


# The frame harness's own save folder for the run (golden_traces.golden_game), not the editor's
HARNESS_SAVE_FOLDER_PREFIX = 'golden-trace-saves-'


def _left_in(temporary_folder: Path) -> list[str]:
    """What is in the temporary folder besides the frame harness's save folder.

    Returns:
        list[str]: The names, sorted.

    """
    return sorted(
        path.name
        for path in temporary_folder.iterdir()
        if not path.name.startswith(HARNESS_SAVE_FOLDER_PREFIX)
    )


def _assert_nothing_written_for(*, picture: Path, temporary_folder: Path) -> None:
    """The sprite beside the picture is as drawn, nothing is new beside it, nothing is left."""
    assert (picture.parent / 'hero.toml').read_bytes() == HAND_DRAWN_SPRITE.encode('utf-8')
    assert sorted(path.name for path in picture.parent.iterdir()) == ['hero.png', 'hero.toml']
    assert _left_in(temporary_folder) == []


# The open flags that write: any of them opens the file to change it (or to create it)
WRITING_OPEN_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
# The audit events of a write, as their arguments name the path (docs.python.org/3/library/
# audit_events.html): every Python-level open, whatever opened it (the builtin open, io.open,
# pathlib, os.open, tempfile), carries its os-level flags; a folder made is os.mkdir
OPEN_AUDIT_EVENT = 'open'
MAKE_FOLDER_AUDIT_EVENT = 'os.mkdir'
OPEN_AUDIT_FLAGS_INDEX = 2
# Where a module's bytecode is cached (``__pycache__`` and its ``.pyc``) as a side effect of
# importing it: the (module, function) pairs every such write passes through, on every Python this
# project runs. The import system's ``_cache_bytecode`` (``SourceLoader.get_code``); py_compile and
# compileall write through ``_write_atomic`` directly, are not imports, and stay noted. Pytest's
# assertion rewriter caches the modules it rewrites (a conftest, a plugin, a test file) its own way
# (``open`` plus ``os.replace`` in ``_write_pyc``, ``os.makedirs`` in ``try_makedirs``). A renamed
# function stops being skipped, so its writes are noted again: a loud failure, never a silent one.
BYTECODE_CACHE_WRITERS = (
    ('importlib._bootstrap_external', '_cache_bytecode'),
    ('_pytest.assertion.rewrite', '_write_pyc'),
    ('_pytest.assertion.rewrite', 'try_makedirs'),
)


class WriteWatch:
    """Where the audit hook notes writes: a list while a test watches, else None.

    An audit hook cannot be removed (``sys.addaudithook``), so one hook is added per process,
    the first time a test watches, and does nothing (one ``is None`` check) whenever no
    ``with files_opened_for_writing()`` is running: watching is scoped to the ``with``, by
    ``noted``, not by the hook's life.
    """

    noted: ClassVar[list[str] | None] = None
    hook_added: ClassVar[bool] = False


def _note_writes(event: str, arguments: tuple[object, ...]) -> None:
    """The audit hook: note a file opened to write, or a folder made, while a test watches.

    It never raises: an exception in an audit hook would fail the audited call itself. The stack
    is read only once the event is known to be a write: reading it raises an audit event of its
    own (``sys._getframe``), which comes back here and must return at once.
    """
    noted = WriteWatch.noted
    if noted is None or not arguments:
        return
    if event == OPEN_AUDIT_EVENT and len(arguments) > OPEN_AUDIT_FLAGS_INDEX:
        flags = arguments[OPEN_AUDIT_FLAGS_INDEX]
        is_a_write = isinstance(flags, int) and bool(flags & WRITING_OPEN_FLAGS)
    else:
        is_a_write = event == MAKE_FOLDER_AUDIT_EVENT
    if is_a_write and not _written_by_the_import_systems_bytecode_cache():
        noted.append(str(arguments[0]))


def _written_by_the_import_systems_bytecode_cache() -> bool:
    """Say whether the audited call is Python's import system caching a module's bytecode.

    A module first imported while a test watches gets its ``__pycache__`` folder and ``.pyc``
    written by the import system (or by pytest's assertion rewriter, for the modules it rewrites),
    not by the code under test. Judged by the code making the call (one of
    ``BYTECODE_CACHE_WRITERS`` is on the stack), never by the path's shape, so a ``.pyc`` the code
    under test wrote itself is still noted.
    """
    frame = inspect.currentframe()
    while frame is not None:
        if (frame.f_globals.get('__name__'), frame.f_code.co_name) in BYTECODE_CACHE_WRITERS:
            return True
        frame = frame.f_back
    return False


@contextlib.contextmanager
def files_opened_for_writing() -> Generator[list[str]]:
    """Note every file Python opens to write, and every folder it makes, while the ``with`` runs.

    Through Python's ``open`` audit event, raised by every Python-level open whatever the route
    (the builtin ``open``, ``io.open``, ``pathlib``, ``os.open``, ``tempfile``, the engine's
    whole-or-nothing writes), with the os-level flags it opens with; and ``os.mkdir``. A file
    written and removed again inside the ``with`` is noted too. Not seen: a file C code opens
    itself (SDL, ``pygame.image.save``); a test's folder comparisons catch one that is left.
    Not noted: Python's import system caching a module's bytecode, which is not the code's own
    write (``_written_by_the_import_systems_bytecode_cache``).

    Yields:
        list[str]: The paths, in order.

    """
    if not WriteWatch.hook_added:
        sys.addaudithook(_note_writes)
        WriteWatch.hook_added = True
    noted: list[str] = []
    WriteWatch.noted = noted
    try:
        yield noted
    finally:
        WriteWatch.noted = None


def _import_from_its_file(*, module_file: Path) -> None:
    """Import a module from its file as Python's import system does, caching its bytecode."""
    spec = required(
        importlib.util.spec_from_file_location(module_file.stem, module_file),
        what=f'an import spec for {module_file}',
    )
    loader = required(spec.loader, what=f'a loader for {module_file}')
    loader.exec_module(importlib.util.module_from_spec(spec))


class TestTheWriteWatch:
    """``files_opened_for_writing`` notes what the code under test writes, not Python's own caches.

    A module first imported while a test watches has its bytecode cached by the import system
    (``__pycache__`` and a ``.pyc``): the shuffled gate once saw ``numpy.ma``'s, in the gate's
    fresh environment, as the editor's writes
    (bugs/2026-12-21-the-write-watch-counted-pythons-bytecode-cache.md).
    """

    def test_the_import_systems_bytecode_cache_is_not_noted(self, tmp_path, monkeypatch):
        """Importing a module for the first time writes its bytecode cache, unnoted."""
        monkeypatch.setattr(sys, 'dont_write_bytecode', False)
        module_file = tmp_path / 'first_imported_while_watching.py'
        module_file.write_text('VALUE = 1\n', encoding='utf-8')

        with files_opened_for_writing() as opened:
            _import_from_its_file(module_file=module_file)

        assert opened == []
        # The control: the import did write its cache, so nothing noted means it was skipped. The
        # cache is where Python names it, which is not beside the source when a cache prefix is
        # set by the environment variable PYTHONPYCACHEPREFIX or sys.pycache_prefix
        assert Path(importlib.util.cache_from_source(str(module_file))).is_file()

    def test_pytests_assertion_rewrite_cache_is_not_noted(self, tmp_path, mocker):
        """A module pytest rewrites has its cache written by pytest's own code, unnoted."""
        module_file = tmp_path / 'rewritten.py'
        module_file.write_text('VALUE = 1\n', encoding='utf-8')
        cache_folder = tmp_path / '__pycache__'
        cache_file = cache_folder / 'rewritten.pytest-cache.pyc'
        code = compile('VALUE = 1\n', str(module_file), 'exec')

        with files_opened_for_writing() as opened:
            made = rewrite.try_makedirs(cache_folder)
            written = rewrite._write_pyc(mocker.Mock(), code, module_file.stat(), cache_file)

        assert opened == []
        # The control: both really wrote, so nothing noted means they were skipped
        assert made
        assert written
        assert cache_file.is_file()

    def test_a_file_opened_to_write_is_noted(self, tmp_path):
        """A write of the code's own is noted, as the editor's would be."""
        written = tmp_path / 'written.toml'

        with files_opened_for_writing() as opened:
            written.write_text('a = 1\n', encoding='utf-8')

        assert opened == [str(written)]

    def test_a_bytecode_cache_written_by_other_code_is_noted(self, tmp_path):
        """Only the import system's own cache writes are skipped, not files shaped like them."""
        cache_folder = tmp_path / '__pycache__'
        cache_file = cache_folder / 'written_by_hand.cpython-315.pyc'

        with files_opened_for_writing() as opened:
            cache_folder.mkdir()
            cache_file.write_bytes(b'')

        assert opened == [str(cache_folder), str(cache_file)]


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAPictureOpensWithNoFileNameAndWritesNothingBesideIt:
    """Opening a picture converts it in memory, writing nothing; it opens with no file name.

    It used to be converted to ``<name>.toml`` beside the picture, replacing a sprite of that
    name without a word and leaving a new file beside every picture opened
    (bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md).
    """

    @pytest.mark.parametrize('way', WAYS_IN)
    def test_the_sprite_beside_it_is_untouched_and_the_picture_opens(
        self, way, picture_beside_a_sprite, temporary_folder
    ):
        """The picture is the canvas's sprite; its folder and the temporary folder are unchanged."""
        with _editor_with_the_picture_opened(way=way, picture=picture_beside_a_sprite) as editor:
            canvas = editor.scene.canvas
            assert not editor.scene.debug_text.text.startswith('Error')
            assert {pixel[:3] for pixel in canvas.pixels} == {PICTURE_COLOR}
            assert len(canvas.pixels) == canvas.pixels_across * canvas.pixels_tall
            assert editor.canvas_screen_rgb(x=1, y=1) == PICTURE_COLOR
            # A fresh start, as after New: quitting loses nothing (the picture is still where
            # it was), and no file name is kept (Save asks for one: the test below)
            assert not editor.scene.has_unsaved_changes()
            # The sprite names the picture: it was loaded from the converted text, so it has no
            # file of its own
            assert canvas.animated_sprite.source_path is None
            assert canvas.animated_sprite.source_name == _named(
                way=way, picture=picture_beside_a_sprite
            )
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    @pytest.mark.parametrize('way', WAYS_IN)
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error converting PNG to bitmappy format'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    def test_a_conversion_its_check_refuses_leaves_nothing(
        self, way, picture_beside_a_sprite, temporary_folder, mocker
    ):
        """The converted text is refused by its check (injected): nothing is loaded or written."""
        mocker.patch.object(
            FileIOManager, '_validate_toml_content', side_effect=ValueError('refused (injected)')
        )

        named = _named(way=way, picture=picture_beside_a_sprite)

        with _editor_with_the_picture_opened(way=way, picture=picture_beside_a_sprite) as editor:
            assert ' '.join(editor.scene.debug_text.text.split()) == (
                f'Error loading sprite: Failed to convert PNG to bitmappy format ({named})'
            )
            assert not editor.scene.has_unsaved_changes()
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    @pytest.mark.parametrize('way', WAYS_IN)
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error converting PNG to bitmappy format'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    def test_a_picture_that_is_no_image_leaves_nothing(
        self, way, picture_beside_a_sprite, temporary_folder
    ):
        """A .png that is not an image is refused; nothing is written anywhere."""
        picture_beside_a_sprite.write_text('not a picture', encoding='utf-8')

        with _editor_with_the_picture_opened(way=way, picture=picture_beside_a_sprite) as editor:
            assert editor.scene.debug_text.text.startswith('Error loading sprite')
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    def test_a_picture_dropped_on_a_film_strip_frame_becomes_that_frame(
        self, picture_beside_a_sprite, temporary_folder
    ):
        """Dropped on a frame's slot, the picture replaces that frame; nothing is written."""
        with player_driven_editor() as editor:
            animation = next(iter(editor.scene.film_strip_sprites))

            editor.drop(
                picture_beside_a_sprite,
                position=editor.frame_position(animation=animation, frame=0),
            )

            frame = editor.scene.canvas.animated_sprite.animation_data[animation][0]
            assert {pixel[:3] for pixel in frame.get_pixel_data()} == {PICTURE_COLOR}
            assert editor.scene.has_unsaved_changes()
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    def test_a_picture_dropped_on_a_film_strip_off_the_frames_is_a_new_frame(
        self, picture_beside_a_sprite, temporary_folder
    ):
        """Dropped on a strip but on none of its frames, the picture is added as the last frame."""
        with player_driven_editor() as editor:
            animation = next(iter(editor.scene.film_strip_sprites))
            frames = editor.scene.canvas.animated_sprite.animation_data[animation]
            frame_count = len(frames)

            editor.drop(
                picture_beside_a_sprite, position=editor.strip_position_off_the_frames(animation)
            )

            frames = editor.scene.canvas.animated_sprite.animation_data[animation]
            assert len(frames) == frame_count + 1
            assert {pixel[:3] for pixel in frames[-1].get_pixel_data()} == {PICTURE_COLOR}
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    @pytest.mark.parametrize('way', WAYS_IN)
    def test_opening_a_picture_writes_no_file_anywhere(
        self, way, picture_beside_a_sprite, temporary_folder
    ):
        """From the editor's start to the picture on its canvas, no file is opened to write.

        In any folder at all, the system's temporary folder included, by any route (the ``open``
        audit event); the run's own (the null device, the frame harness's save folder) aside.
        The folders are compared too.
        """
        with (
            files_opened_for_writing() as opened,
            _editor_with_the_picture_opened(way=way, picture=picture_beside_a_sprite) as editor,
        ):
            assert {pixel[:3] for pixel in editor.scene.canvas.pixels} == {PICTURE_COLOR}

        # The frame harness's own save folder, made as the run starts, is the run's, not the
        # editor's; so is the null device. Only the folder's making is skipped: a write into it
        # is still seen
        assert [
            path
            for path in opened
            if path != os.devnull and not Path(path).name.startswith(HARNESS_SAVE_FOLDER_PREFIX)
        ] == []
        _assert_nothing_written_for(
            picture=picture_beside_a_sprite, temporary_folder=temporary_folder
        )

    def test_save_asks_for_a_name_after_a_picture(self, picture_beside_a_sprite, temporary_folder):
        """The opened picture has no file name: Save's box starts empty, never the picture's."""
        with player_driven_editor() as editor:
            _drop_the_picture_on_the_canvas(editor, picture_beside_a_sprite)

            editor.click_menu('Save')

            save_dialog = editor.manager.active_scene
            assert isinstance(save_dialog, SaveDialogScene)
            assert not save_dialog.dialog.input_box.text
            editor.press_and_settle(pygame.K_ESCAPE)
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )


WITHHELD_RELEASE_REASON = (
    "a dialog that leaves for another dialog on a key's press is given none of the frame's later "
    'releases (SceneManager._withholds_release_from_leaving_scene, '
    'bugs/2026-12-29-a-one-frame-escape-quits-after-a-next-scene-switch.md)'
)


def _press_and_settle_leaving_the_dialog(editor: PlayerDrivenEditor, key: int) -> None:
    """Press and release a key in one frame that leaves a dialog for another, then settle.

    The key's release is withheld from the dialog it leaves, so it is declared as discarded.
    """
    release = key_event(event_type=pygame.KEYUP, key=key)
    editor.run_frame(
        key_event(event_type=pygame.KEYDOWN, key=key),
        release,
        expected_discards=ExpectedDiscards(events=(release,), reason=WITHHELD_RELEASE_REASON),
    )
    editor.settle()


def _save_as(editor: PlayerDrivenEditor, *, file_name: str, asks_first: bool = True) -> None:
    """Click Save in the menu, type the name and press Enter, as the player does.

    ``asks_first``: the name is taken, so Enter leaves the Save dialog for the question.
    """
    editor.click_menu('Save')
    save_dialog = editor.manager.active_scene
    assert isinstance(save_dialog, SaveDialogScene)
    editor.type_text(file_name)
    if asks_first:
        _press_and_settle_leaving_the_dialog(editor, pygame.K_RETURN)
    else:
        editor.press_and_settle(pygame.K_RETURN)


def _the_question(editor: PlayerDrivenEditor) -> ConfirmationDialogScene:
    """The confirmation dialog the editor shows now.

    Returns:
        ConfirmationDialogScene: The dialog.

    """
    question = editor.manager.active_scene
    assert isinstance(question, ConfirmationDialogScene), (
        f'No question was asked: {type(question).__name__} is showing'
    )
    return question


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestSaveAsksBeforeReplacingAFile:
    """Save over a file that is there already asks first: Cancel writes nothing, Replace writes.

    It used to replace the file without a word, a sprite the player drew included
    (bugs/2026-12-17-save-replaces-a-file-without-asking.md). The question is the editor's own
    confirmation dialog, the one its quit prompt uses; its focus starts on Cancel.
    """

    def test_cancel_leaves_the_file_as_it_was(self, picture_beside_a_sprite, temporary_folder):
        """Esc on the question: the sprite there is untouched; the Save dialog keeps the name."""
        with player_driven_editor() as editor:
            _drop_the_picture_on_the_canvas(editor, picture_beside_a_sprite)

            _save_as(editor, file_name='hero.toml')
            question = _the_question(editor)
            assert question.choices[question.cancel_choice].label == 'Cancel'
            _press_and_settle_leaving_the_dialog(editor, pygame.K_ESCAPE)

            save_dialog = editor.manager.active_scene
            assert isinstance(save_dialog, SaveDialogScene)
            assert save_dialog.dialog.input_box.text == 'hero.toml'
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    def test_enter_at_once_chooses_cancel(self, picture_beside_a_sprite, temporary_folder):
        """A second Enter, pressed by habit, keeps the file: the focus starts on Cancel."""
        with player_driven_editor() as editor:
            _drop_the_picture_on_the_canvas(editor, picture_beside_a_sprite)

            _save_as(editor, file_name='hero.toml')
            _the_question(editor)
            _press_and_settle_leaving_the_dialog(editor, pygame.K_RETURN)

            assert isinstance(editor.manager.active_scene, SaveDialogScene)
            _assert_nothing_written_for(
                picture=picture_beside_a_sprite, temporary_folder=temporary_folder
            )

    def test_replace_writes_the_drawing_over_the_file(
        self, picture_beside_a_sprite, temporary_folder
    ):
        """Clicking Replace saves the canvas over the file, and the drawing counts as saved."""
        with player_driven_editor() as editor:
            _drop_the_picture_on_the_canvas(editor, picture_beside_a_sprite)

            _save_as(editor, file_name='hero.toml')
            question = _the_question(editor)
            (replace_index,) = [
                index for index, choice in enumerate(question.choices) if choice.label == 'Replace'
            ]
            editor.click(question.panel.button_rects_on_screen()[replace_index].center)

            assert editor.manager.active_scene is editor.scene
            saved_text = (picture_beside_a_sprite.parent / 'hero.toml').read_text(encoding='utf-8')
            assert saved_text != HAND_DRAWN_SPRITE
            saved = tomllib.loads(saved_text)
            assert {
                (color['red'], color['green'], color['blue'])
                for color in saved['colors'].values()
                if color.get('alpha', 255) != 0
            } == {PICTURE_COLOR}
            assert not editor.scene.has_unsaved_changes()
            assert sorted(path.name for path in picture_beside_a_sprite.parent.iterdir()) == [
                'hero.png',
                'hero.toml',
            ]
            assert _left_in(temporary_folder) == []

    def test_a_new_name_saves_without_a_question(self, picture_beside_a_sprite, temporary_folder):
        """Nothing is there under the name: Save writes it at once, as before."""
        with player_driven_editor() as editor:
            _drop_the_picture_on_the_canvas(editor, picture_beside_a_sprite)

            _save_as(editor, file_name='villain.toml', asks_first=False)

            assert editor.manager.active_scene is editor.scene
            assert (picture_beside_a_sprite.parent / 'villain.toml').is_file()
            assert (picture_beside_a_sprite.parent / 'hero.toml').read_bytes() == (
                HAND_DRAWN_SPRITE.encode('utf-8')
            )
            assert _left_in(temporary_folder) == []

    def test_the_quit_prompts_save_asks_too_and_replace_then_quits(
        self, picture_beside_a_sprite, temporary_folder
    ):
        """Quit, Save..., an existing name: the same question; Replace saves, then the run ends."""
        with player_driven_editor() as editor:
            canvas = editor.scene.canvas
            editor.click(canvas.rect.center)
            assert editor.scene.has_unsaved_changes()
            editor.run_frame(pygame.event.Event(pygame.QUIT))
            editor.settle()
            # The quit prompt's focus starts on Save...
            _press_and_settle_leaving_the_dialog(editor, pygame.K_RETURN)
            assert isinstance(editor.manager.active_scene, SaveDialogScene)
            editor.type_text('hero.toml')
            _press_and_settle_leaving_the_dialog(editor, pygame.K_RETURN)

            question = _the_question(editor)
            assert editor.manager.quit_requested is False
            editor.press_and_settle(pygame.K_LEFT)
            editor.press_and_settle(pygame.K_RETURN)

            assert editor.manager.quit_requested is True
            assert (picture_beside_a_sprite.parent / 'hero.toml').read_text(
                encoding='utf-8'
            ) != HAND_DRAWN_SPRITE
            assert question.choices[question.focused_choice].label == 'Replace'
            assert _left_in(temporary_folder) == []


def _notice(editor: RunningEditor) -> str:
    """The editor's notice box as the player reads it (whitespace folded)."""
    return ' '.join(editor.scene.debug_text.text.split())


class TestEveryDropIsTakenRefusedOrNotMine:
    """A drop gets one answer: taken, refused with its reason, or not mine (the next target asks).

    A refused drop is told to the player in the editor's notice box, the one a failed load uses,
    and no second target handles it. The rule failed three ways: a file of a kind its target does
    not take was ignored without a word, and a picture a film strip could not read was shown but
    answered as not taken, so the drop went on to the canvas
    (bugs/2026-12-27-bitmappy-drops-that-are-not-taken-say-why.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('file_name', 'content'),
        [
            pytest.param('notes.txt', b'hello', id='text file'),
            pytest.param('sprite.toml', CONVERTED_TOML.encode(), id='sprite file'),
        ],
    )
    @pytest.mark.parametrize('where', ['frame', 'strip'])
    def test_a_file_a_film_strip_does_not_take_is_refused_with_its_reason(
        self, file_name, content, where, tmp_path
    ):
        """A text or sprite file on a film strip: the notice says the strip takes pictures."""
        dropped = tmp_path / file_name
        dropped.write_bytes(content)
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            frames_before = list(editor.scene.canvas.animated_sprite.animations['strip_1'])

            (_drop_on_a_frame if where == 'frame' else _drop_on_the_film_strip)(editor, dropped)

            assert list(editor.scene.canvas.animated_sprite.animations['strip_1']) == frames_before
            shown = _notice(editor)
        assert shown.startswith('Drop not taken: ')
        assert 'film strip takes pictures' in shown
        assert shown.endswith(f'({dropped})')

    @pytest.mark.draws_frames
    def test_a_file_the_canvas_does_not_take_is_refused_with_its_reason(self, tmp_path, mocker):
        """A text file on the canvas: nothing loads, and the notice says what the canvas takes."""
        dropped = tmp_path / 'notes.txt'
        dropped.write_text('hello', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            _drop_on_the_canvas(editor, dropped)

            assert canvas_sprite.loaded_paths() == []
            shown = _notice(editor)
        assert shown.startswith('Drop not taken: ')
        assert 'canvas takes sprite files and pictures' in shown
        assert shown.endswith(f'({dropped})')

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('extension', ['.png', '.jpg', '.jpeg', '.bmp', '.gif'])
    def test_the_canvas_takes_every_picture_format_a_film_strip_takes(
        self, extension, tmp_path, mocker
    ):
        """A picture of any format the strips take loads on the canvas, as a .png does."""
        picture = tmp_path / f'picture{extension}'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)
            if extension == '.gif':
                # pygame cannot save a GIF: the smallest valid one, a single red pixel
                picture.write_bytes(_ONE_PIXEL_GIF)
            else:
                editor.write_picture(picture, color=(200, 20, 30))
            sprite_before = editor.scene.canvas.animated_sprite

            _drop_on_the_canvas(editor, picture)

            assert canvas_sprite.loaded_paths() == [str(picture)]
            assert editor.scene.canvas.animated_sprite is not sprite_before
            assert editor.scene.canvas.animated_sprite.name == 'imported_from_picture'
            assert not _notice(editor).startswith(('Drop not taken', 'Error'))

    @pytest.mark.draws_frames
    def test_a_drop_on_nothing_is_not_anyones_and_says_nothing(self, tmp_path, mocker):
        """A file dropped where no target is: every target says not mine, and no notice shows."""
        dropped = tmp_path / 'notes.txt'
        dropped.write_text('hello', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)
            notice_before = editor.scene.debug_text.text

            editor.drop_file_at(dropped, position=editor.empty_place())

            assert canvas_sprite.loaded_paths() == []
            assert editor.scene.debug_text.text == notice_before

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(*_STRIP_CONVERSION_FAILS)
    def test_a_picture_a_film_strip_cannot_read_is_not_handed_on_to_the_canvas(
        self, tmp_path, mocker
    ):
        """A refused drop is handled once: with a strip over the canvas, the canvas never sees it.

        The strip showed the failure but answered as not taken, so the drop went on to the
        canvas, which loaded it a second time if the pointer was over it as well.
        """
        broken = tmp_path / 'broken.png'
        broken.write_bytes(b'not png data')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)
            strip = editor.strip_sprite('strip_1')
            strip.rect.center = editor.scene.canvas.rect.center
            strip.film_strip_widget.rect.center = strip.rect.center

            _drop_on_the_canvas(editor, broken)

            assert canvas_sprite.loaded_paths() == []
            # The strip's one report, not the canvas's own as well
            assert len(canvas_sprite.reported_failures()) == 1
            shown = _notice(editor)
        assert shown.startswith('Error loading sprite: ')


class TestAFilmStripThatRaisesEndsTheDrop:
    """A strip that raises is a refusal that ends the drop, shown once through the one reporter.

    It used to be skipped with a log line, so a drop the strip owned (the pointer over it) went
    on to the next strip or the canvas, against the one-answer rule
    (bugs/2026-12-28-bitmappy-drop-path-follow-ups.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error in film strip drop handler'
    )
    def test_the_canvas_under_a_strip_that_raises_never_sees_the_drop(self, tmp_path, mocker):
        """A strip over the canvas raises: the canvas loads nothing and the error is shown once."""
        picture = tmp_path / 'picture.png'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)
            editor.write_picture(picture, color=(12, 200, 34))
            mocker.patch.object(
                editor.strip_sprite('strip_1'),
                'on_drop_file_event',
                side_effect=ValueError('broken strip'),
            )
            sprite_before = editor.scene.canvas.animated_sprite

            _drop_on_the_canvas(editor, picture)

            assert canvas_sprite.loaded_paths() == []
            assert editor.scene.canvas.animated_sprite is sprite_before
            ((file_name, error),) = canvas_sprite.reported_failures()
            assert file_name == str(picture)
            assert str(error) == 'broken strip'
            shown = _notice(editor)
        assert shown.startswith('Error loading sprite: ')
        assert 'broken strip' in shown

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error in film strip drop handler'
    )
    def test_the_strips_after_one_that_raises_are_not_asked(self, tmp_path, mocker):
        """Two strips, the first raises: the second, which would take the picture, is not asked."""
        picture = tmp_path / 'picture.png'
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.scene.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path, animation_names=['raises', 'would_take']
                )
            )
            editor.settle()
            editor.write_picture(picture, color=(12, 200, 34))
            mocker.patch.object(
                editor.strip_sprite('raises'),
                'on_drop_file_event',
                side_effect=OSError('broken strip'),
            )
            asked_next = mocker.spy(editor.strip_sprite('would_take'), 'on_drop_file_event')

            editor.drop_file_at(
                picture, position=editor.frame_position(animation='would_take', frame=0)
            )

            assert asked_next.call_count == 0
            assert 'broken strip' in _notice(editor)


# The smallest valid GIF: one red pixel
_ONE_PIXEL_GIF = bytes.fromhex(
    '47494638396101000100800000ff00000000002c00000000010001000002024401003b'
)

_DROPPED_FILES = {
    'text file': ('notes.txt', b'hello'),
    'sprite file': ('sprite.toml', CONVERTED_TOML.encode()),
    'picture': ('picture.png', None),
    'unreadable picture': ('broken.png', b'not png data'),
}
_DROP_PLACES = ('frame', 'film strip', 'canvas')


def _drops_on_targets():
    """Every file on every target, with the errors that drop logs.

    Yields:
        pytest.param: (kind of file, target), marked with the records it logs.

    """
    for kind in _DROPPED_FILES:
        for place in _DROP_PLACES:
            records = []
            if kind == 'unreadable picture':
                records = (
                    [_CONVERSION_FAILS, _CANVAS_REFUSES]
                    if place == 'canvas'
                    else [_STRIP_CONVERSION_FAILS]
                )
            marks = list(starmap(pytest.mark.expected_log, records))
            yield pytest.param(kind, place, id=f'{kind}-{place}', marks=marks)


class TestADropOnATargetIsNeverSilent:
    """The invariant behind the drop rule: every drop on a target changes the editor or says why.

    Whatever the file and whichever target it lands on, the editor either used it (its sprite's
    frames changed) or told the player in the notice box; and the canvas is asked at most once.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('kind', 'place'), list(_drops_on_targets()))
    def test_a_drop_on_a_target_changes_the_editor_or_says_why(self, kind, place, tmp_path, mocker):
        """Every file on every target: used, or shown in the notice, and never loaded twice."""
        file_name, content = _DROPPED_FILES[kind]
        dropped = tmp_path / file_name
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            if content is None:
                editor.write_picture(dropped, color=(12, 200, 34))
            else:
                dropped.write_bytes(content)
            canvas_sprite = _WatchedCanvas(editor, mocker)
            editor.scene.debug_text.text = 'before the drop'
            before = _frames_as_held(editor)

            {
                'frame': _drop_on_a_frame,
                'film strip': _drop_on_the_film_strip,
                'canvas': _drop_on_the_canvas,
            }[place](editor, dropped)

            changed = _frames_as_held(editor) != before
            told = editor.scene.debug_text.text != 'before the drop'
            assert changed or told
            assert len(canvas_sprite.loaded_paths()) <= 1


def _frames_as_held(editor: RunningEditor) -> tuple[object, ...]:
    """The canvas's sprite and every frame's pixels, to tell whether a drop changed them.

    Returns:
        tuple[object, ...]: The sprite (itself) and each animation's frames' pixel lists.

    """
    sprite = editor.scene.canvas.animated_sprite
    return (
        sprite,
        {
            name: [list(frame.get_pixel_data()) for frame in frames]
            for name, frames in sprite.animations.items()
        },
    )
