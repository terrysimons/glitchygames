"""Tests for bitmappy.file_io.FileIOManager.

Covers drop handling (film strips, the canvas, PNG and TOML files), the PNG-to-TOML conversion
pipeline on real PNG files written to tmp_path, TOML validation, and loading a converted sprite's
first frame into the canvas.
"""

from __future__ import annotations

import contextlib
import copy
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
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_manager,
)

from bitmappy.file_io import FileIOManager
from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames import events
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.scripted_sessions import PostedPolledInput, polled_input_follows
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.ui.dialogs import ConfirmationDialogScene, LoadDialogScene, SaveDialogScene
from glitchygames.ui.menus import MenuItem
from glitchygames.user_files import install_user_files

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


def _set_mouse_position(*, position: tuple[int, int]) -> None:
    """Make the frame's polled mouse position ``position``."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=position,
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        ),
    )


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
    """Test on_drop_file_event routing."""

    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy.file_io', 'Could not get file size')
    def test_missing_file_is_ignored(self, tmp_path):
        """A path that cannot be stat'ed stops the drop before any handler runs."""

        def must_not_be_asked(event: events.DropFileEvent) -> bool:
            pytest.fail('the film strip was asked about a file that does not exist')

        editor = StandInEditor(
            film_strip_sprites={'strip': StandInStrip(handler=must_not_be_asked)}
        )

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=tmp_path / 'missing.png'))

    def test_film_strip_that_handles_the_drop_wins(self, tmp_path):
        """The first film strip returning True consumes the drop; the canvas is not asked."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        handled_events: list[object] = []

        def handle(event: events.DropFileEvent) -> bool:
            handled_events.append(event)
            return True

        editor = StandInEditor(
            film_strip_sprites={
                'declines': StandInStrip(handler=_declines),
                'handles': StandInStrip(handler=handle),
            },
        )
        event = _drop_event(file_path=dropped_file)

        FileIOManager(editor).on_drop_file_event(event)

        assert handled_events == [event]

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

    def test_toml_dropped_on_the_canvas_is_loaded(self, tmp_path):
        """A TOML file dropped over the canvas is loaded into the canvas sprite."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        canvas_sprite = StandInCanvas(rect=pygame.Rect(0, 0, 100, 100))
        editor = StandInEditor(canvas=canvas_sprite)
        _set_mouse_position(position=(10, 10))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=dropped_file))

        assert canvas_sprite.loaded_paths == [str(dropped_file)]

    def test_drop_outside_the_canvas_is_ignored(self, tmp_path):
        """A file dropped away from the canvas loads nothing."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        canvas_sprite = StandInCanvas(rect=pygame.Rect(0, 0, 100, 100))
        editor = StandInEditor(canvas=canvas_sprite)
        _set_mouse_position(position=(500, 500))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=dropped_file))

        assert canvas_sprite.loaded_paths == []

    def test_png_dropped_on_the_canvas_is_handed_to_the_canvas_unconverted(self, tmp_path):
        """A PNG over the canvas goes to the canvas's load, which converts it as Load does.

        Nothing is written beside it (it used to be converted to a TOML next to it:
        bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md).
        """
        png_path = _write_png(path=tmp_path / 'block.png', size=(2, 2), fill=(10, 20, 30))
        canvas_sprite = StandInCanvas(
            rect=pygame.Rect(0, 0, 100, 100), pixels_across=2, pixels_tall=2
        )
        editor = StandInEditor(canvas=canvas_sprite)
        _set_mouse_position(position=(1, 1))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=png_path))

        assert canvas_sprite.loaded_paths == [str(png_path)]
        assert sorted(path.name for path in tmp_path.iterdir()) == ['block.png']

    @pytest.mark.expected_log('ERROR', 'game.tools.bitmappy.file_io', 'Could not get file size')
    def test_a_dropped_file_that_cannot_be_read_is_reported_to_the_player(self, tmp_path):
        """A file gone before it could be read: the canvas reports it, nothing is loaded."""
        canvas_sprite = StandInCanvas(rect=pygame.Rect(0, 0, 100, 100))
        editor = StandInEditor(canvas=canvas_sprite)
        _set_mouse_position(position=(1, 1))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=tmp_path / 'gone.toml'))

        assert canvas_sprite.loaded_paths == []
        ((file_name, error),) = canvas_sprite.reported_failures
        assert file_name == str(tmp_path / 'gone.toml')
        assert isinstance(error, FileNotFoundError)

    def test_unsupported_file_type_is_ignored(self, tmp_path):
        """A dropped .txt file over the canvas loads nothing."""
        text_file = tmp_path / 'notes.txt'
        text_file.write_text('hello', encoding='utf-8')
        canvas_sprite = StandInCanvas(rect=pygame.Rect(0, 0, 100, 100))
        editor = StandInEditor(canvas=canvas_sprite)
        _set_mouse_position(position=(1, 1))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=text_file))

        assert canvas_sprite.loaded_paths == []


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

    def test_first_frame_pixels_reach_the_canvas_and_mini_view(self, restore_onion_skinning):
        """The first frame's pixels are copied, transparent magenta made opaque."""
        mini_view = FakeMiniView()
        canvas_sprite = StandInCanvas(
            animated_sprite=FakeAnimatedSprite({'idle': [_two_by_one_frame()]}),
            mini_view=mini_view,
        )
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_dropped_file('sprite.toml')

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
        'Could not find canvas sprite to load the dropped file',
    )
    def test_no_canvas_sprite_loads_nothing(self):
        """An editor still being built, with no canvas, loads nothing."""
        editor = StandInEditor()

        FileIOManager(editor)._load_dropped_file('sprite.toml')

    def test_sprite_without_animations_leaves_canvas_pixels_alone(self):
        """A loaded sprite with no animations transfers no pixels."""
        canvas_sprite = StandInCanvas(animated_sprite=FakeAnimatedSprite({}))
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_dropped_file('sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]
        assert canvas_sprite.redraw_count == 2

    def test_animation_without_frames_leaves_canvas_pixels_alone(self):
        """An animation with no frames transfers no pixels."""
        canvas_sprite = StandInCanvas(animated_sprite=FakeAnimatedSprite({'idle': []}))
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_dropped_file('sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]

    def test_nothing_loaded_leaves_canvas_pixels_alone(self):
        """A canvas whose load produced no animated sprite keeps its pixels."""
        canvas_sprite = StandInCanvas(animated_sprite=None)
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(canvas=canvas_sprite)

        FileIOManager(editor)._load_dropped_file('sprite.toml')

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

        FileIOManager(StandInEditor(canvas=canvas_sprite))._load_dropped_file('refused.toml')

        assert canvas_sprite.loaded_paths == ['refused.toml']
        assert canvas_sprite.pixels == [(1, 2, 3, 255), (4, 5, 6, 255)]
        assert (canvas_sprite.border_updates, canvas_sprite.redraw_count) == (0, 0)
        assert (mini_view.pixels, mini_view.redraw_count) == ([], 0)
        # The canvas reported it itself: the drop does not report it again
        assert canvas_sprite.reported_failures == []

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.file_io', 'Error loading dropped file into editor'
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
            FileIOManager(editor)._load_dropped_file('picture.png')

        assert any('Error loading dropped file' in message for message in caplog.messages)
        # Shown to the player too, under the file they dropped (review sibling sweep of
        # bugs/2026-12-13-browser-failed-file-open-is-silent.md)
        ((file_name, error),) = canvas_sprite.reported_failures
        assert file_name == 'picture.png'
        assert str(error) == 'cannot read'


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
        with running_editor_manager() as manager:
            editor = RunningEditor(manager)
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


def _drop_on_the_canvas(editor: UndoingEditor, path: Path) -> None:
    """Drop the file on the canvas."""
    editor.drop_file_at(path, position=editor.scene.canvas.rect.center)


def _drop_on_a_frame(editor: UndoingEditor, path: Path) -> None:
    """Drop the file on the first frame's thumbnail (a picture replaces that frame)."""
    editor.drop_file_at(path, position=editor.frame_position(animation='strip_1', frame=0))


def _drop_on_the_film_strip(editor: UndoingEditor, path: Path) -> None:
    """Drop the file on the film strip off its frames (a picture becomes a new frame)."""
    editor.drop_file_at(path, position=editor.strip_position_off_the_frames('strip_1'))


def _open_with_the_load_dialog(editor: UndoingEditor, path: Path) -> None:
    """Open the file as the Load dialog does."""
    editor.scene.load_named_file(str(path))
    editor.settle()


def _open_from_the_browser(editor: UndoingEditor, path: Path) -> None:
    """Open the file as a browser's file picker hands it over."""
    editor.scene.load_opened_file(path)
    editor.settle()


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
            for kind, content in files.items():
                yield pytest.param(
                    way,
                    file_name,
                    content,
                    id=f'{way_name}-{kind}',
                    marks=list(starmap(pytest.mark.expected_log, records)),
                )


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
        self, way, file_name, content, tmp_path
    ):
        """A painted second frame is shown; the refused file leaves all of it, and is named.

        Its history has a step to undo and one to redo, and both still work afterwards.
        """
        refused = tmp_path / file_name
        refused.write_bytes(content)
        saved = tmp_path / 'saved.toml'
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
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

            way(editor, refused)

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
        assert shown.endswith(f'({refused})')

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
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            without_a_file = _what_the_editor_holds(editor, saved=saved)
        with running_editor_manager(extra_arguments=['--file', str(refused)]) as manager:
            editor = UndoingEditor(manager)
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
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            loads = mocker.spy(type(editor.scene.canvas), 'on_load_file_event')

            _drop_on_the_canvas(editor, dropped)

            assert loads.call_count == 1
            assert loads.spy_return is True
            canvas = editor.scene.canvas
            assert canvas.animated_sprite.name == 'x'
            assert list(canvas.pixels) == _shown_frame_pixels(editor) == [(9, 9, 9, 255)]


# A picture opened in the real editor writes nothing beside it: see the bug record
# bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md

PICTURE_COLOR = (40, 120, 200)
# A sprite of the picture's name that the player drew by hand, beside the picture
HAND_DRAWN_SPRITE = '# Drawn by hand: no conversion may replace it\n' + CONVERTED_TOML


class PlayerDrivenEditor(RunningEditor):
    """The running editor driven as a player drives it: every event goes through the engine.

    Each event is posted with ``post_input_event`` and reaches the editor in the engine's frame;
    the frame's input snapshot follows the posted events (``PostedPolledInput``), so a drop reads
    the mouse position the posted motion left, as on the desktop.
    """

    def __init__(self, manager, *, posted_input: PostedPolledInput) -> None:
        """Hold the frame manager, its editor and the posted input the snapshots show."""
        super().__init__(manager)
        self.posted_input = posted_input

    def run_frame(self, *frame_events: pygame.event.Event) -> None:
        """Post the events as the player's input, then run one frame of the editor."""
        for event in frame_events:
            self.posted_input.follow(event)
            post_input_event(event)
        self.manager.run_frame()

    def move_mouse(self, position: tuple[int, int]) -> None:
        """Move the mouse to a screen position, no button held."""
        self.run_frame(
            pygame.event.Event(pygame.MOUSEMOTION, pos=position, rel=(0, 0), buttons=(0, 0, 0))
        )

    def drop(self, path: Path, *, position: tuple[int, int]) -> None:
        """Drop a file with the mouse at a screen position, then settle."""
        self.move_mouse(position)
        self.run_frame(pygame.event.Event(pygame.DROPFILE, file=str(path)))
        self.settle()

    def click(self, position: tuple[int, int]) -> None:
        """Click the left mouse button at a screen position, then settle."""
        self.move_mouse(position)
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
        self.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=1))
        self.settle()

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

    def press_and_settle(self, key: int) -> None:
        """Press and release a key, then settle."""
        self.press_key(key)
        self.settle()


@contextlib.contextmanager
def player_driven_editor(*, extra_arguments: Sequence[str] = ()) -> Generator[PlayerDrivenEditor]:
    """Run the real editor, driven through the engine's input path, and stop it afterwards.

    Args:
        extra_arguments: More command-line arguments for the editor (``--file PATH``).

    Yields:
        The running editor, settled.

    """
    posted_input = PostedPolledInput()
    with (
        running_editor_manager(extra_arguments=extra_arguments) as manager,
        polled_input_follows(posted_input),
    ):
        editor = PlayerDrivenEditor(manager, posted_input=posted_input)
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
    (folder / 'hero.toml').write_text(HAND_DRAWN_SPRITE, encoding='utf-8')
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

    It never raises: an exception in an audit hook would fail the audited call itself.
    """
    noted = WriteWatch.noted
    if noted is None or not arguments:
        return
    if event == OPEN_AUDIT_EVENT and len(arguments) > OPEN_AUDIT_FLAGS_INDEX:
        flags = arguments[OPEN_AUDIT_FLAGS_INDEX]
        if isinstance(flags, int) and flags & WRITING_OPEN_FLAGS:
            noted.append(str(arguments[0]))
    elif event == MAKE_FOLDER_AUDIT_EVENT:
        noted.append(str(arguments[0]))


@contextlib.contextmanager
def files_opened_for_writing() -> Generator[list[str]]:
    """Note every file Python opens to write, and every folder it makes, while the ``with`` runs.

    Through Python's ``open`` audit event, raised by every Python-level open whatever the route
    (the builtin ``open``, ``io.open``, ``pathlib``, ``os.open``, ``tempfile``, the engine's
    whole-or-nothing writes), with the os-level flags it opens with; and ``os.mkdir``. A file
    written and removed again inside the ``with`` is noted too. Not seen: a file C code opens
    itself (SDL, ``pygame.image.save``); a test's folder comparisons catch one that is left.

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


def _save_as(editor: PlayerDrivenEditor, *, file_name: str) -> None:
    """Click Save in the menu, type the name and press Enter, as the player does."""
    editor.click_menu('Save')
    save_dialog = editor.manager.active_scene
    assert isinstance(save_dialog, SaveDialogScene)
    editor.type_text(file_name)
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
            editor.press_and_settle(pygame.K_ESCAPE)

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
            editor.press_and_settle(pygame.K_RETURN)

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

            _save_as(editor, file_name='villain.toml')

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
            editor.press_and_settle(pygame.K_RETURN)
            assert isinstance(editor.manager.active_scene, SaveDialogScene)
            editor.type_text('hero.toml')
            editor.press_and_settle(pygame.K_RETURN)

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
