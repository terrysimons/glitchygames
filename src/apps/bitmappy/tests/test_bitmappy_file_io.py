"""Tests for bitmappy.file_io.FileIOManager.

Covers drop handling (film strips, the canvas, PNG and TOML files), the PNG-to-TOML conversion
pipeline on real PNG files written to tmp_path, TOML validation, and loading a converted sprite's
first frame into the canvas.
"""

from __future__ import annotations

import copy
import logging
import tomllib
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import write_sprite_of_colored_animations
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_with_posted_input,
)

from bitmappy.canvas_fit import CANVAS_AREA_MAXIMUM_WIDTH, available_canvas_height
from bitmappy.constants import LARGE_SPRITE_DIMENSION
from bitmappy.file_io import FileIOManager
from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames import events
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.ui.dialogs import NewCanvasDialogScene
from glitchygames.ui.menus import MenuItem
from tests.interrupted_writes import cut_writes_short

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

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

    def __init__(self, *, handler: Callable[[events.DropFileEvent], bool]) -> None:
        """Hold the handler the drop is given to."""
        self.handler = handler

    def on_drop_file_event(self, event: events.DropFileEvent) -> bool:
        """Give the drop to the handler.

        Returns:
            What the handler returns: True when it took the drop.

        """
        return self.handler(event)


class StandInEditor:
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


def _declines(event: events.DropFileEvent) -> bool:
    """A strip's handler that does not take the drop.

    Returns:
        False.

    """
    return False


class FakeMiniView:
    """The canvas mini view: pixels, dirty flags and redraw count."""

    def __init__(self) -> None:
        """Start with no pixels and no redraws."""
        self.pixels: list[tuple[int, ...]] = []
        self.dirty = 0
        self.redraw_count = 0

    def force_redraw(self) -> None:
        """Count a redraw."""
        self.redraw_count += 1


class FakeAnimatedSprite:
    """An animated sprite with named animations of real SpriteFrames."""

    def __init__(self, animations: dict[str, list[SpriteFrame]]) -> None:
        """Hold the animations by name."""
        self.animation_data = animations

    @property
    def animations(self) -> dict[str, list[SpriteFrame]]:
        """Each animation's frames, by name (AnimatedSprite.animations)."""
        return self.animation_data


class StandInCanvas:
    """The editor's canvas as FileIOManager uses it (``protocols.FileIOCanvas``).

    A drop target (where it is and its size in pixels) and what loads a file: a load gives it
    the fixed animated sprite it was built with.
    """

    def __init__(
        self,
        *,
        rect: pygame.Rect | None = None,
        pixels_across: int = 32,
        pixels_tall: int = 32,
        animated_sprite: FakeAnimatedSprite | None = None,
        mini_view: FakeMiniView | None = None,
    ) -> None:
        """Hold where the canvas is, its size and the sprite to load; start with no pixels."""
        self.rect = rect
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self._sprite_to_load = animated_sprite
        self.animated_sprite: FakeAnimatedSprite | None = None
        self.mini_view = mini_view
        self.loaded_paths: list[str] = []
        self.pixels: list[tuple[int, ...]] = []
        self.dirty = 0
        self.redraw_count = 0
        self.border_updates = 0
        self.reported_failures: list[tuple[str, Exception]] = []

    def on_load_file_event(self, event: events.HashableEvent | str) -> bool:
        """Load the configured sprite, remembering the requested file.

        Returns:
            True: the load finished.

        """
        self.loaded_paths.append(str(event))
        self.animated_sprite = self._sprite_to_load
        return True

    def _update_border_thickness(self) -> None:
        """Count border updates."""
        self.border_updates += 1

    def report_load_failure(self, *, file_name: str, error: Exception) -> None:
        """Record a failed load the canvas would show the player."""
        self.reported_failures.append((file_name, error))

    def request_redraw(self) -> None:
        """Count repaint requests and mark the canvas, as the real canvas's request does."""
        self.redraw_count += 1
        self.dirty = 1


def _two_by_one_frame() -> SpriteFrame:
    """Build a 2x1 frame: a transparent magenta pixel and an opaque red one.

    Returns:
        The frame.

    """
    surface = pygame.Surface((2, 1), pygame.SRCALPHA)
    surface.set_at((0, 0), (255, 0, 255, 0))
    surface.set_at((1, 0), (255, 0, 0, 255))
    return SpriteFrame(surface)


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

            assert declines.spy_return is False
            handled_events = [call.args[0] for call in handles.call_args_list]
            assert [event.file for event in handled_events] == [str(dropped_file)]
            assert handles.spy_return is True

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error in film strip drop handler'
    )
    def test_film_strip_error_moves_on_to_the_next_strip(self, tmp_path):
        """A film strip that raises is logged and the next strip still gets the drop."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        handled_events: list[object] = []

        def broken(event: events.DropFileEvent) -> bool:
            msg = 'broken strip'
            raise ValueError(msg)

        def handle(event: events.DropFileEvent) -> bool:
            handled_events.append(event)
            return True

        editor = StandInEditor(
            film_strip_sprites={
                'broken': StandInStrip(handler=broken),
                'handles': StandInStrip(handler=handle),
            },
        )

        assert FileIOManager(editor)._try_film_strip_drop(_drop_event(file_path=dropped_file))
        assert len(handled_events) == 1

    def test_no_film_strip_handles_it_returns_false(self):
        """With every strip declining, the film strip pass reports the drop unhandled."""
        editor = StandInEditor(film_strip_sprites={'declines': StandInStrip(handler=_declines)})

        assert FileIOManager(editor)._try_film_strip_drop(_drop_event(file_path='x')) is False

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
    def test_png_dropped_on_the_canvas_is_converted_then_loaded(self, tmp_path, mocker):
        """A PNG over the canvas is converted to a TOML next to it, which is then loaded."""
        png_path = _write_png(path=tmp_path / 'block.png', size=(2, 2), fill=(10, 20, 30))
        with running_editor_with_posted_input(
            RunningEditor, extra_arguments=['--size', '2x2']
        ) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(png_path, position=editor.scene.canvas.rect.center)

            converted_path = tmp_path / 'block.toml'
            assert canvas_sprite.loaded_paths() == [str(converted_path)]
            assert tomllib.loads(converted_path.read_text(encoding='utf-8'))['colors'] == {
                '.': {'red': 10, 'green': 20, 'blue': 30},
                '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
            }

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error converting PNG to bitmappy format'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Failed to convert PNG to bitmappy format'
    )
    def test_png_that_fails_to_convert_loads_nothing(self, tmp_path, mocker):
        """A file named .png that is not an image is reported and not loaded."""
        broken_png = tmp_path / 'broken.png'
        broken_png.write_text('not a png', encoding='utf-8')
        with running_editor_with_posted_input(RunningEditor) as editor:
            canvas_sprite = _WatchedCanvas(editor, mocker)

            editor.drop_file_at(broken_png, position=editor.scene.canvas.rect.center)

            assert canvas_sprite.loaded_paths() == []
            assert not (tmp_path / 'broken.toml').exists()
            # The player is told, not only the log (it used to be logged only)
            ((file_name, error),) = canvas_sprite.reported_failures()
            assert file_name == str(broken_png)
            assert str(error) == 'Failed to convert PNG to bitmappy format'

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

        output_path = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert output_path == str(tmp_path / 'two.toml')
        data = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))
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

        output_path = FileIOManager(StandInEditor()).convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        pixels = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))['sprite']['pixels']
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

        output_path = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        data = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))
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

        output_path = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        data = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))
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

        output_path = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        data = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))
        assert data['sprite']['pixels'] == '█.\n'

    def test_opaque_pixels_of_an_alpha_png_keep_their_color(self, tmp_path):
        """An alpha PNG whose pixels are all opaque converts without magenta."""
        png_path = _write_png(path=tmp_path / 'opaque.png', size=(1, 1), fill=(9, 8, 7, 255))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=1, pixels_tall=1))

        output_path = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        data = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))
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

        output_path = FileIOManager(editor).convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        sprite_text = Path(output_path).read_text(encoding='utf-8')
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
    def test_content_with_any_line_end_passes(self, tmp_path, line_end):
        """A converted file with CRLF or lone-CR line ends validates as with LF."""
        toml_path = tmp_path / 'ok.toml'
        toml_path.write_bytes(CONVERTED_TOML.replace('\n', line_end).encode('utf-8'))

        FileIOManager(StandInEditor())._validate_toml_content(toml_path)

    def test_valid_content_passes(self, tmp_path):
        """A file with sprite, colors and a color definition validates."""
        toml_path = tmp_path / 'ok.toml'
        toml_path.write_text(CONVERTED_TOML, encoding='utf-8')

        FileIOManager(StandInEditor())._validate_toml_content(toml_path)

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
    def test_incomplete_content_raises_value_error(self, tmp_path, content, message):
        """Missing sections or color definitions are rejected."""
        toml_path = tmp_path / 'bad.toml'
        toml_path.write_text(content, encoding='utf-8')

        with pytest.raises(ValueError, match=message):
            FileIOManager(StandInEditor())._validate_toml_content(toml_path)


class TestLoadConvertedSprite:
    """Test loading a converted sprite into the canvas."""

    def test_first_frame_pixels_reach_the_canvas_and_mini_view(self, restore_onion_skinning):
        """The first frame's pixels are copied, transparent magenta made opaque."""
        mini_view = FakeMiniView()
        canvas_sprite = StandInCanvas(
            animated_sprite=FakeAnimatedSprite({'idle': [_two_by_one_frame()]}),
            mini_view=mini_view,
        )
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_converted_sprite('sprite.toml', dropped_file='sprite.toml')

        # The transparent pixel stays the key, magenta at alpha 0, on the canvas
        expected_pixels = [TRANSPARENCY_KEY_COLOR, (255, 0, 0, 255)]
        assert canvas_sprite.loaded_paths == ['sprite.toml']
        assert canvas_sprite.pixels == expected_pixels
        assert canvas_sprite.border_updates == 1
        assert canvas_sprite.dirty == 1
        assert mini_view.pixels == expected_pixels
        assert mini_view.pixels is not canvas_sprite.pixels
        assert mini_view.dirty == 1
        assert mini_view.redraw_count == 1

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.file_io',
        'Could not find canvas sprite to load converted file',
    )
    def test_no_canvas_sprite_loads_nothing(self):
        """An editor still being built, with no canvas, loads nothing."""
        editor = StandInEditor()

        FileIOManager(editor)._load_converted_sprite('sprite.toml', dropped_file='sprite.toml')

    def test_sprite_without_animations_leaves_canvas_pixels_alone(self):
        """A loaded sprite with no animations transfers no pixels."""
        canvas_sprite = StandInCanvas(animated_sprite=FakeAnimatedSprite({}))
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_converted_sprite('sprite.toml', dropped_file='sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]
        assert canvas_sprite.redraw_count == 2

    def test_animation_without_frames_leaves_canvas_pixels_alone(self):
        """An animation with no frames transfers no pixels."""
        canvas_sprite = StandInCanvas(animated_sprite=FakeAnimatedSprite({'idle': []}))
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_converted_sprite('sprite.toml', dropped_file='sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]

    def test_nothing_loaded_leaves_canvas_pixels_alone(self):
        """A canvas whose load produced no animated sprite keeps its pixels."""
        canvas_sprite = StandInCanvas(animated_sprite=None)
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_converted_sprite('sprite.toml', dropped_file='sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]
        assert canvas_sprite.redraw_count == 2

    def test_a_load_the_canvas_refuses_goes_no_further(self, restore_onion_skinning):
        """The canvas has shown why: the pixels, the border, the mini view and redraws stay.

        bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md: the first frame of the
        sprite the canvas kept was copied into its pixel list, also when another was shown.
        """

        class RefusingCanvas(StandInCanvas):
            def on_load_file_event(self, event: events.HashableEvent | str) -> bool:
                self.loaded_paths.append(str(event))
                return False

        mini_view = FakeMiniView()
        canvas_sprite = RefusingCanvas(
            animated_sprite=FakeAnimatedSprite({'idle': [_two_by_one_frame()]}),
            mini_view=mini_view,
        )
        canvas_sprite.animated_sprite = FakeAnimatedSprite({'idle': [_two_by_one_frame()]})
        canvas_sprite.pixels = [(1, 2, 3, 255), (4, 5, 6, 255)]

        FileIOManager(StandInEditor(canvas=canvas_sprite))._load_converted_sprite(
            'refused.toml', dropped_file='refused.toml'
        )

        assert canvas_sprite.loaded_paths == ['refused.toml']
        assert canvas_sprite.pixels == [(1, 2, 3, 255), (4, 5, 6, 255)]
        assert (canvas_sprite.border_updates, canvas_sprite.redraw_count) == (0, 0)
        assert (mini_view.pixels, mini_view.redraw_count) == ([], 0)
        # The canvas reported it itself: the drop does not report it again
        assert canvas_sprite.reported_failures == []

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error loading converted sprite into editor'
    )
    def test_load_error_is_logged_not_raised(self, caplog):
        """An error inside the canvas load is caught and logged."""

        class BrokenCanvas(StandInCanvas):
            def on_load_file_event(self, event: events.HashableEvent | str) -> bool:
                msg = 'cannot read'
                raise OSError(msg)

        canvas_sprite = BrokenCanvas()
        editor = StandInEditor(canvas=canvas_sprite)

        with caplog.at_level(logging.ERROR, logger='game.tools.bitmappy.file_io'):
            FileIOManager(editor)._load_converted_sprite(
                'converted.toml', dropped_file='picture.png'
            )

        assert any('Error loading converted sprite' in message for message in caplog.messages)
        # Shown to the player too, under the file they dropped (review sibling sweep of
        # bugs/2026-12-13-browser-failed-file-open-is-silent.md)
        ((file_name, error),) = canvas_sprite.reported_failures
        assert file_name == 'picture.png'
        assert str(error) == 'cannot read'


class TestPngConversionSaveIsWholeOrNothing:
    """An interrupted conversion leaves an earlier TOML as it was.

    bugs/2026-11-21-sprite-saves-are-not-atomic.md
    """

    def test_a_save_stopped_part_way_leaves_the_earlier_file_whole(self, tmp_path, mocker):
        png_path = _write_png(path=tmp_path / 'two.png', size=(2, 1), fill=(1, 2, 3))
        toml_path = tmp_path / 'two.toml'
        toml_path.write_text('the earlier file, whole\n', encoding='utf-8')

        with (
            cut_writes_short(mocker=mocker, characters=10),
            pytest.raises(KeyboardInterrupt),
        ):
            FileIOManager(StandInEditor())._save_and_validate_toml(
                str(png_path), '[sprite]\nname = "two"\n'
            )

        assert toml_path.read_text(encoding='utf-8') == 'the earlier file, whole\n'
        assert sorted(path.name for path in tmp_path.iterdir()) == ['two.png', 'two.toml']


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
        'ERROR', 'game.tools.bitmappy.file_io', 'Failed to convert PNG to bitmappy format'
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
_DROP_CONVERSION_FAILS = (
    'ERROR',
    'game.tools.bitmappy.file_io',
    'Failed to convert PNG to bitmappy format',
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
    assert editor.manager.active_scene is editor.scene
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
        'canvas drop': (_drop_on_the_canvas, [_CONVERSION_FAILS, _DROP_CONVERSION_FAILS]),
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

            named = way(editor, refused)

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
    assert editor.manager.active_scene is editor.scene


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
