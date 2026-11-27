"""Tests for bitmappy.file_io.FileIOManager.

Covers drop handling (film strips, the canvas, PNG and TOML files), the PNG-to-TOML conversion
pipeline on real PNG files written to tmp_path, TOML validation, and loading a converted sprite's
first frame into the canvas.
"""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pygame
import pytest

from bitmappy.file_io import FileIOManager
from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames import events
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.sprites.frame import SpriteFrame
from tests.interrupted_writes import cut_writes_short

if TYPE_CHECKING:
    from collections.abc import Callable

    from bitmappy.protocols import DropCanvas, DropTarget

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


class StandInCanvas:
    """The editor's canvas as FileIOManager reads it (``protocols.DropCanvas``)."""

    def __init__(
        self,
        *,
        rect: pygame.Rect | None = None,
        pixels_across: int = 32,
        pixels_tall: int = 32,
    ) -> None:
        """Hold where the canvas is and its size in pixels."""
        self.rect = rect
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall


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
        canvas: DropCanvas | None = None,
        film_strip_sprites: dict[str, DropTarget] | None = None,
        all_sprites: list[object] | None = None,
    ) -> None:
        """Hold the canvas, the film strips and the scene's sprites."""
        self.canvas = canvas
        self.film_strip_sprites: dict[str, DropTarget] = film_strip_sprites or {}
        self.all_sprites: list[object] = all_sprites or []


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
        self._animations = animations

    @property
    def animations(self) -> dict[str, list[SpriteFrame]]:
        """Each animation's frames, by name (AnimatedSprite.animations)."""
        return self._animations


class FakeCanvasSprite:
    """A canvas sprite that loads a fixed animated sprite on on_load_file_event."""

    def __init__(
        self,
        *,
        animated_sprite: FakeAnimatedSprite | None,
        mini_view: FakeMiniView | None = None,
    ) -> None:
        """Remember the sprite to load and start with an empty canvas."""
        self._sprite_to_load = animated_sprite
        self.animated_sprite: FakeAnimatedSprite | None = None
        self.mini_view = mini_view
        self.loaded_paths: list[str] = []
        self.pixels: list[tuple[int, ...]] = []
        self.dirty = 0
        self.redraw_count = 0
        self.border_updates = 0

    def on_load_file_event(self, event: events.HashableEvent | str) -> None:
        """Load the configured sprite, remembering the requested file."""
        self.loaded_paths.append(str(event))
        self.animated_sprite = self._sprite_to_load

    def _update_border_thickness(self) -> None:
        """Count border updates."""
        self.border_updates += 1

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


class RgbColor(tuple):
    """A three-component color with r, g and b attributes, like an RGB surface's colors."""

    __slots__ = ()

    @property
    def r(self) -> int:
        """Red component."""
        return self[0]

    @property
    def g(self) -> int:
        """Green component."""
        return self[1]

    @property
    def b(self) -> int:
        """Blue component."""
        return self[2]


class RgbSurface:
    """A one-pixel surface whose get_at returns a three-component color."""

    def __init__(self, *, color: RgbColor) -> None:
        """Hold the single pixel's color."""
        self.color = color

    def get_size(self) -> tuple[int, int]:
        """Return the one-pixel size.

        Returns:
            (1, 1).

        """
        return (1, 1)

    def get_at(self, position: tuple[int, int]) -> RgbColor:
        """Return the pixel's color.

        Returns:
            The color.

        """
        return self.color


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
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        editor = StandInEditor(
            canvas=StandInCanvas(rect=pygame.Rect(0, 0, 100, 100)),
            all_sprites=[object(), canvas_sprite],
        )
        _set_mouse_position(position=(10, 10))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=dropped_file))

        assert canvas_sprite.loaded_paths == [str(dropped_file)]

    def test_drop_outside_the_canvas_is_ignored(self, tmp_path):
        """A file dropped away from the canvas loads nothing."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        editor = StandInEditor(
            canvas=StandInCanvas(rect=pygame.Rect(0, 0, 100, 100)),
            all_sprites=[canvas_sprite],
        )
        _set_mouse_position(position=(500, 500))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=dropped_file))

        assert canvas_sprite.loaded_paths == []

    def test_png_dropped_on_the_canvas_is_converted_then_loaded(self, tmp_path):
        """A PNG over the canvas is converted to a TOML next to it, which is then loaded."""
        png_path = _write_png(path=tmp_path / 'block.png', size=(2, 2), fill=(10, 20, 30))
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        editor = StandInEditor(
            canvas=StandInCanvas(rect=pygame.Rect(0, 0, 100, 100), pixels_across=2, pixels_tall=2),
            all_sprites=[canvas_sprite],
        )
        _set_mouse_position(position=(1, 1))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=png_path))

        converted_path = tmp_path / 'block.toml'
        assert canvas_sprite.loaded_paths == [str(converted_path)]
        assert tomllib.loads(converted_path.read_text(encoding='utf-8'))['colors'] == {
            '.': {'red': 10, 'green': 20, 'blue': 30},
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }

    def test_png_that_fails_to_convert_loads_nothing(self, tmp_path):
        """A file named .png that is not an image is reported and not loaded."""
        broken_png = tmp_path / 'broken.png'
        broken_png.write_text('not a png', encoding='utf-8')
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        editor = StandInEditor(
            canvas=StandInCanvas(rect=pygame.Rect(0, 0, 100, 100)),
            all_sprites=[canvas_sprite],
        )
        _set_mouse_position(position=(1, 1))

        FileIOManager(editor).on_drop_file_event(_drop_event(file_path=broken_png))

        assert canvas_sprite.loaded_paths == []
        assert not (tmp_path / 'broken.toml').exists()

    def test_unsupported_file_type_is_ignored(self, tmp_path):
        """A dropped .txt file over the canvas loads nothing."""
        text_file = tmp_path / 'notes.txt'
        text_file.write_text('hello', encoding='utf-8')
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        editor = StandInEditor(
            canvas=StandInCanvas(rect=pygame.Rect(0, 0, 100, 100)),
            all_sprites=[canvas_sprite],
        )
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

        output_path = FileIOManager(editor)._convert_png_to_bitmappy(str(png_path))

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

        output_path = FileIOManager(StandInEditor())._convert_png_to_bitmappy(str(png_path))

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

        output_path = FileIOManager(editor)._convert_png_to_bitmappy(str(png_path))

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

        output_path = FileIOManager(editor)._convert_png_to_bitmappy(str(png_path))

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

        output_path = FileIOManager(editor)._convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        data = tomllib.loads(Path(output_path).read_text(encoding='utf-8'))
        assert data['sprite']['pixels'] == '█.\n'

    def test_opaque_pixels_of_an_alpha_png_keep_their_color(self, tmp_path):
        """An alpha PNG whose pixels are all opaque converts without magenta."""
        png_path = _write_png(path=tmp_path / 'opaque.png', size=(1, 1), fill=(9, 8, 7, 255))
        editor = StandInEditor(canvas=StandInCanvas(pixels_across=1, pixels_tall=1))

        output_path = FileIOManager(editor)._convert_png_to_bitmappy(str(png_path))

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

        output_path = FileIOManager(editor)._convert_png_to_bitmappy(str(png_path))

        assert output_path is not None
        sprite_text = Path(output_path).read_text(encoding='utf-8')
        assert _drawn_colors(sprite_text=sprite_text) == [
            (255, 0, 255, 255),
            TRANSPARENCY_KEY_COLOR,
            (200, 10, 10, 255),
            (10, 200, 10, 128),
        ]
        assert tomllib.loads(sprite_text)['sprite']['pixels'][1] == '█'

    def test_unreadable_png_returns_none(self, tmp_path):
        """A file that pygame cannot load converts to nothing."""
        broken_png = tmp_path / 'broken.png'
        broken_png.write_bytes(b'\x00\x01')

        assert FileIOManager(StandInEditor())._convert_png_to_bitmappy(str(broken_png)) is None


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
            ('[colors]\n[colors."#"]\n', 'no \\[sprite\\] section'),
            ('[sprite]\n', 'no \\[colors\\] section'),
            ('[sprite]\n[colors]\n', 'no color definitions'),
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
        canvas_sprite = FakeCanvasSprite(
            animated_sprite=FakeAnimatedSprite({'idle': [_two_by_one_frame()]}),
            mini_view=mini_view,
        )
        editor = StandInEditor(all_sprites=[canvas_sprite])

        FileIOManager(editor)._load_converted_sprite('sprite.toml')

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

    def test_no_canvas_sprite_loads_nothing(self):
        """Without a sprite that loads files, nothing happens."""
        editor = StandInEditor(all_sprites=[object()])

        FileIOManager(editor)._load_converted_sprite('sprite.toml')

    def test_sprite_without_animations_leaves_canvas_pixels_alone(self):
        """A loaded sprite with no animations transfers no pixels."""
        canvas_sprite = FakeCanvasSprite(animated_sprite=FakeAnimatedSprite({}))
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(all_sprites=[canvas_sprite])

        FileIOManager(editor)._load_converted_sprite('sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]
        assert canvas_sprite.redraw_count == 2

    def test_animation_without_frames_leaves_canvas_pixels_alone(self):
        """An animation with no frames transfers no pixels."""
        canvas_sprite = FakeCanvasSprite(animated_sprite=FakeAnimatedSprite({'idle': []}))
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(all_sprites=[canvas_sprite])

        FileIOManager(editor)._load_converted_sprite('sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]

    def test_nothing_loaded_leaves_canvas_pixels_alone(self):
        """A canvas whose load produced no animated sprite keeps its pixels."""
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        canvas_sprite.pixels = [(1, 2, 3, 255)]
        editor = StandInEditor(all_sprites=[canvas_sprite])

        FileIOManager(editor)._load_converted_sprite('sprite.toml')

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]
        assert canvas_sprite.redraw_count == 2

    def test_load_error_is_logged_not_raised(self, caplog):
        """An error inside the canvas load is caught and logged."""

        class BrokenCanvasSprite(FakeCanvasSprite):
            def on_load_file_event(self, event: events.HashableEvent | str) -> None:
                msg = 'cannot read'
                raise OSError(msg)

        editor = StandInEditor(all_sprites=[BrokenCanvasSprite(animated_sprite=None)])

        with caplog.at_level(logging.ERROR, logger='game.tools.bitmappy.file_io'):
            FileIOManager(editor)._load_converted_sprite('sprite.toml')

        assert any('Error loading converted sprite' in message for message in caplog.messages)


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


class TestStandInOnlyBranches:
    """Guards that only a stand-in reaches: the real editor's objects always have these members.

    Kept for the owner to decide (plans/2026-11-26-ty-checks-the-tests.md): a film strip without
    a drop handler, a loaded sprite without animations, a canvas sprite without an animated
    sprite, a frame without an image, and a surface whose colors have no alpha (a pygame
    Surface's get_at always returns four components).
    """

    def test_strip_without_a_drop_handler_is_skipped(self, tmp_path):
        """A film strip with no drop handler is passed over; the next strip gets the drop."""
        dropped_file = tmp_path / 'sprite.toml'
        dropped_file.write_text(CONVERTED_TOML, encoding='utf-8')
        handled_events: list[events.DropFileEvent] = []

        def handle(event: events.DropFileEvent) -> bool:
            handled_events.append(event)
            return True

        editor = StandInEditor(
            film_strip_sprites={
                'no handler': object(),  # type: ignore[dict-item]
                'handles': StandInStrip(handler=handle),
            },
        )
        event = _drop_event(file_path=dropped_file)

        FileIOManager(editor).on_drop_file_event(event)

        assert handled_events == [event]

    def test_animated_sprite_without_animations_attribute_transfers_nothing(self):
        """A loaded object with no _animations attribute is not an animation source."""
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)
        canvas_sprite.animated_sprite = SimpleNamespace()  # type: ignore[assignment]
        canvas_sprite.pixels = [(1, 2, 3, 255)]

        FileIOManager(StandInEditor())._transfer_loaded_sprite_pixels(canvas_sprite)

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]

    def test_canvas_without_an_animated_sprite_attribute_transfers_nothing(self):
        """A canvas sprite with no animated_sprite attribute has nothing to transfer."""
        canvas_sprite = SimpleNamespace(pixels=[(1, 2, 3, 255)])

        FileIOManager(StandInEditor())._transfer_loaded_sprite_pixels(canvas_sprite)  # type: ignore[arg-type]

        assert canvas_sprite.pixels == [(1, 2, 3, 255)]

    def test_frame_without_an_image_changes_nothing(self):
        """A frame with no image has no pixels to transfer."""
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)

        FileIOManager(StandInEditor())._apply_frame_pixels_to_canvas(
            canvas_sprite,
            SimpleNamespace(image=None),  # type: ignore[arg-type]
        )

        assert canvas_sprite.pixels == []

    def test_three_component_colors_become_opaque_rgba(self):
        """A surface whose colors have no alpha component yields opaque RGBA pixels."""
        canvas_sprite = FakeCanvasSprite(animated_sprite=None)

        FileIOManager(StandInEditor())._apply_frame_pixels_to_canvas(
            canvas_sprite,
            SimpleNamespace(image=RgbSurface(color=RgbColor((7, 8, 9)))),  # type: ignore[arg-type]
        )

        assert canvas_sprite.pixels == [(7, 8, 9, 255)]
