"""Bitmappy sprite functionality tests."""

import logging
import os
import tomllib

import pygame
import pytest

from glitchygames.sprites import (
    BitmappySprite,
    FocusableSingletonBitmappySprite,
    Singleton,
    SingletonBitmappySprite,
)
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.bitmappy_sprite import _glyph_colors
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.sprites.sprite_text import sprite_to_text
from glitchygames.sprites.sprite_toml import CURRENT_SPRITE_FORMAT_VERSION
from tests.interrupted_writes import cut_writes_short
from tests.logged_messages import logged_message
from tests.sprites.frame_surface_reference import CountingColorMap, glyph_colors_per_pixel


class TestBitmappySprite:
    """Test BitmappySprite functionality."""

    def test_bitmappy_sprite_initialization_with_filename(self, tmp_path):
        """A BitmappySprite given a filename loads that file's pixels and size."""
        sprite_path = tmp_path / 'two_colors.toml'
        sprite_path.write_text(
            '[sprite]\n'
            'name = "two_colors"\n'
            'pixels = """\n'
            'RG\n'
            'GR\n'
            'RG\n'
            '"""\n'
            '[colors.R]\nred = 255\ngreen = 0\nblue = 0\n'
            '[colors.G]\nred = 0\ngreen = 255\nblue = 0\n',
            encoding='utf-8',
        )

        sprite = BitmappySprite(x=5, y=7, filename=str(sprite_path))

        assert isinstance(sprite, BitmappySprite)
        assert sprite.filename == str(sprite_path)
        assert sprite.name == 'two_colors'
        assert (sprite.width, sprite.height) == (2, 3)
        assert (sprite.rect.x, sprite.rect.y, sprite.rect.width, sprite.rect.height) == (
            5,
            7,
            2,
            3,
        )
        red, green = [255, 0, 0], [0, 255, 0]
        assert pygame.surfarray.array3d(sprite.image).transpose(1, 0, 2).tolist() == [
            [red, green],
            [green, red],
            [red, green],
        ]

    @pytest.mark.expected_log('WARNING', 'game.sprites', 'pixel rows repaired')
    def test_bitmappy_sprite_fallback_pads_like_the_engine(self):
        """The fallback static loader pads a short row with transparent pixels to the longest.

        It used to take the width from the first row, so a longer later row was cut.
        """
        data = {
            'sprite': {'name': 'short', 'pixels': 'R\nRR\n'},
            'colors': {'R': {'red': 255, 'green': 0, 'blue': 0}},
        }

        image, _rect, _name = BitmappySprite()._static_sprite_from_toml_data(data)

        assert image.get_size() == (2, 2)
        assert tuple(image.get_at((1, 0)))[:3] == (255, 0, 255)
        assert tuple(image.get_at((1, 1)))[:3] == (255, 0, 0)

    @pytest.mark.expected_log('WARNING', 'game.sprites', 'pixel rows repaired')
    def test_bitmappy_sprite_fallback_drops_a_u0000_palette_key(self):
        """A palette key U+0000 can't color the padding: the padded pixel stays transparent."""
        data = {
            'sprite': {'name': 'short', 'pixels': 'R\nRR\n'},
            'colors': {
                'R': {'red': 255, 'green': 0, 'blue': 0},
                '\x00': {'red': 0, 'green': 255, 'blue': 0},
            },
        }

        image, _rect, _name = BitmappySprite()._static_sprite_from_toml_data(data)

        assert tuple(image.get_at((1, 0)))[:3] == (255, 0, 255)

    def test_bitmappy_sprite_initialization_without_filename(self):
        """Test BitmappySprite initialization without filename."""
        sprite = BitmappySprite()

        assert isinstance(sprite, BitmappySprite)
        assert not sprite.filename

    def test_bitmappy_sprite_initialization_with_focusable(self):
        """Test BitmappySprite initialization with focusable."""
        sprite = BitmappySprite(focusable=True)

        assert isinstance(sprite, BitmappySprite)
        assert sprite.focusable

    @pytest.mark.expected_log(
        'ERROR',
        'game.sprites',
        "<class 'glitchygames.sprites.bitmappy_sprite.BitmappySprite'> has",
        count=2,
    )
    def test_bitmappy_sprite_initialization_with_zero_dimensions(self):
        """A BitmappySprite with no file and no size cannot make its surface."""
        with pytest.raises(pygame.error, match=r'Can\'t create Surface\(\(0, 0\)\)'):
            BitmappySprite(x=0, y=0, width=0, height=0)

    def test_bitmappy_sprite_load_method(self, mocker):
        """When the factory refuses a file, the static loader's image gives the pixels."""
        sprite = BitmappySprite()
        image = pygame.Surface((2, 1), pygame.SRCALPHA)
        image.fill((1, 2, 3, 128))
        image.set_at((1, 0), (9, 9, 9, 255))

        mock_load = mocker.patch(
            'glitchygames.sprites.BitmappySprite._load_static_only',
            return_value=(image, image.get_rect(), 'pair'),
        )
        mock_factory = mocker.patch('glitchygames.sprites.SpriteFactory.load_sprite')
        mock_factory.side_effect = ValueError('Factory failed')
        sprite.load('test.toml')

        mock_load.assert_called_once_with('test.toml')
        assert (sprite.pixels_across, sprite.pixels_tall) == (2, 1)
        assert sprite.pixels == [(1, 2, 3, 128), (9, 9, 9, 255)]

    def test_the_static_fallback_keeps_the_key_through_a_save(self, mocker, tmp_path):
        """When the factory fails, the static loader still reads the key as the key, alpha 0.

        A save then writes it as the key, never as a visible magenta (version 2: only alpha 0
        hides, so an opaque reading of the key would turn the background magenta).
        """
        source = tmp_path / 'keyed.toml'
        source.write_text(
            '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
            '[sprite]\nname = "keyed"\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n'
            'pixels = """\na█\n"""\n\n'
            '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n\n'
            '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n',
            encoding='utf-8',
        )
        mocker.patch(
            'glitchygames.sprites.SpriteFactory.load_sprite',
            side_effect=ValueError('Factory failed'),
        )
        sprite = BitmappySprite(x=0, y=0, filename=str(source))
        saved = tmp_path / 'saved.toml'

        sprite.save(str(saved))

        assert sprite.pixels[1] == (255, 0, 255, 0)
        written = tomllib.loads(saved.read_text(encoding='utf-8'))
        first_glyph, second_glyph = written['sprite']['pixels'].strip()
        assert second_glyph == '█'
        assert written['colors'][first_glyph] == {'red': 1, 'green': 2, 'blue': 3}
        assert all(color.get('alpha') != 255 for color in written['colors'].values())

    def test_bitmappy_sprite_load_method_fallback(self, mocker):
        """Test BitmappySprite load method fallback."""
        sprite = BitmappySprite()

        mock_load = mocker.patch('glitchygames.sprites.BitmappySprite._load_static_only')
        mock_factory = mocker.patch('glitchygames.sprites.SpriteFactory.load_sprite')
        mock_factory.side_effect = ValueError('Factory failed')
        mock_load.side_effect = Exception('Load failed')
        with pytest.raises(Exception, match='Load failed'):
            sprite.load('test.toml')

    def test_bitmappy_sprite_save_method(self, mocker):
        """Test BitmappySprite save method."""
        sprite = BitmappySprite()

        mock_save = mocker.patch('glitchygames.sprites.BitmappySprite._save_static_only')
        sprite.save('test.toml')
        mock_save.assert_called_once_with(
            'test.toml', 'toml', version=CURRENT_SPRITE_FORMAT_VERSION
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites',
        "Pixel glyphs ['?'] are not in the sprite's colors; drawing them transp",
    )
    @pytest.mark.expected_log('WARNING', 'game.sprites', 'pixel rows repaired')
    def test_bitmappy_sprite_inflate_method(self, tmp_path):
        """inflate_from_file reads a TOML file's name, size and pixels."""
        sprite = BitmappySprite()
        sprite_path = tmp_path / 'test.toml'
        sprite_path.write_text(
            '[sprite]\nname = "tiny"\npixels = """\nRG\nG?\n"""\n'
            '[colors.R]\nred = 255\ngreen = 0\nblue = 0\n'
            '[colors.G]\nred = 0\ngreen = 255\nblue = 0\n',
            encoding='utf-8',
        )

        result = sprite.inflate_from_file(str(sprite_path))

        # '?' has no color, so it is the transparency key (magenta at alpha 0)
        assert result == {
            'pixels': [(255, 0, 0), (0, 255, 0), (0, 255, 0), (255, 0, 255, 0)],
            'width': 2,
            'height': 2,
            'name': 'tiny',
        }

    def test_bitmappy_sprite_save_static_only_method(self, tmp_path):
        """_save_static_only writes the sprite's pixels as TOML that loads back the same."""
        sprite = BitmappySprite(width=2, height=1, name='pair')
        sprite.pixels = [(255, 0, 0), (0, 0, 255)]
        saved_path = tmp_path / 'test.toml'

        sprite._save_static_only(str(saved_path))

        reloaded = BitmappySprite().inflate_from_file(str(saved_path))
        assert reloaded['name'] == 'pair'
        assert reloaded['pixels'] == [(255, 0, 0), (0, 0, 255)]

    def test_bitmappy_sprite_save_static_only_method_unsupported_format(self, mocker):
        """Test BitmappySprite save_static_only method with unsupported format."""
        sprite = BitmappySprite()

        # Use pytest logger wrapper to suppress logs during successful runs
        mock_log = mocker.patch.object(sprite, 'log')
        with pytest.raises(ValueError, match='Unsupported format: xml'):
            sprite._save_static_only('test.xml', 'xml')

        # Verify the EXCEPTION log message was called (inside except block)
        mock_log.exception.assert_called_once()
        # Check that the log message contains the expected content
        call_args = logged_message(mock_log.exception.call_args)
        assert 'Error in save' in call_args


class TestBitmappySpriteHelpers:
    """Test BitmappySprite helper methods for save, pixel string, and color map."""

    def test_bitmappy_sprite_save_static_only_unsupported_format_error(self, mocker):
        """Test BitmappySprite save_static_only with unsupported format error."""
        sprite = BitmappySprite()

        # Use pytest logger wrapper to suppress logs during successful runs
        mock_log = mocker.patch.object(sprite, 'log')
        with pytest.raises(ValueError, match='Unsupported format: xml'):
            sprite._save_static_only('test.xml', 'xml')

        # Verify the EXCEPTION log message was called (inside except block)
        mock_log.exception.assert_called_once()
        # Check that the log message contains the expected content
        call_args = logged_message(mock_log.exception.call_args)
        assert 'Error in save' in call_args

    def test_bitmappy_sprite_save_static_only_method_unsupported_format_json(self, mocker):
        """Test BitmappySprite save_static_only method with unsupported format."""
        sprite = BitmappySprite()

        # Use pytest logger wrapper to suppress logs during successful runs
        mock_log = mocker.patch.object(sprite, 'log')
        with pytest.raises(ValueError, match='Unsupported format: json'):
            sprite._save_static_only('test.json', 'json')

        # Verify the EXCEPTION log message was called (inside except block)
        mock_log.exception.assert_called_once()
        # Check that the log message contains the expected content
        call_args = logged_message(mock_log.exception.call_args)
        assert 'Error in save' in call_args


class TestSingleton:
    """Test Singleton functionality."""

    def test_singleton_creation(self):
        """Test singleton creation."""
        singleton = Singleton()
        assert isinstance(singleton, Singleton)


class TestSingletonBitmappySprite:
    """Test SingletonBitmappySprite functionality."""

    def test_singleton_bitmappy_sprite_creation(self):
        """Test SingletonBitmappySprite creation."""
        sprite = SingletonBitmappySprite()

        assert isinstance(sprite, SingletonBitmappySprite)
        assert isinstance(sprite, BitmappySprite)
        # The default size: a real 32x32 surface
        assert (sprite.pixels_across, sprite.pixels_tall) == (32, 32)
        assert sprite.image.get_size() == (32, 32)
        assert sprite.rect.size == (32, 32)
        assert not sprite.filename
        assert sprite.pixels == []


class TestFocusableSingletonBitmappySprite:
    """Test FocusableSingletonBitmappySprite functionality."""

    def test_focusable_singleton_bitmappy_sprite_creation(self):
        """Test FocusableSingletonBitmappySprite creation."""
        sprite = FocusableSingletonBitmappySprite()

        assert isinstance(sprite, FocusableSingletonBitmappySprite)
        assert isinstance(sprite, BitmappySprite)
        # The default size: a real 32x32 surface
        assert (sprite.pixels_across, sprite.pixels_tall) == (32, 32)
        assert sprite.image.get_size() == (32, 32)
        assert sprite.rect.size == (32, 32)
        assert not sprite.filename
        assert sprite.pixels == []
        assert sprite.focusable


def _static_square_text(*, size: int) -> str:
    """Return a static sprite file, size pixels square, of one color.

    Returns:
        str: The TOML text.

    """
    rows = '\n'.join('a' * size for _ in range(size))
    return (
        f'[sprite]\nname = "square"\npixels = """\n{rows}\n"""\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n'
    )


class TestDebugLoggingDoesNotGrowWithTheSprite:
    """Loading and saving at DEBUG log about the sprite, never its text or pixel rows."""

    @staticmethod
    def _logged_characters(caplog, tmp_path, *, size: int) -> int:
        """Load the square both ways and save it, returning the characters logged.

        Returns:
            int: The total length of every logged message.

        """
        sprite_file = tmp_path / f'square{size}.toml'
        sprite_file.write_text(_static_square_text(size=size), encoding='utf-8')
        caplog.clear()
        sprite = BitmappySprite(width=size, height=size)
        sprite._load_static_toml(str(sprite_file))
        sprite._inflate_toml(str(sprite_file))
        sprite.pixels = [(1, 2, 3)] * (size * size)
        sprite.save(str(tmp_path / f'saved{size}.toml'))
        return sum(len(record.getMessage()) for record in caplog.records)

    def test_a_large_sprite_logs_no_more_than_a_small_one(self, caplog, tmp_path):
        """A 64-pixel square logs what a 16-pixel one logs, give or take its numbers.

        Both are past every capped sample a log line takes (BitmappySprite logs 10 pixels).
        """
        caplog.set_level(logging.DEBUG)

        small = self._logged_characters(caplog, tmp_path, size=16)
        large = self._logged_characters(caplog, tmp_path, size=64)

        assert large - small < 64


# --- Format versioning: the [glitchygames] header --------------------------------------------


def test_a_static_save_writes_the_format_header_first_and_loads_back(tmp_path):
    """The static save (the one sprite writer) starts the file with the current header."""
    sprite = BitmappySprite(width=2, height=1, name='pair')
    sprite.pixels = [(255, 0, 0), (0, 0, 255)]
    saved_path = tmp_path / 'test.toml'

    sprite._save_static_only(str(saved_path))

    assert saved_path.read_text(encoding='utf-8').startswith(
        f'[glitchygames]\nkind = "sprite"\nversion = {CURRENT_SPRITE_FORMAT_VERSION}\n'
    )
    assert BitmappySprite().inflate_from_file(str(saved_path))['name'] == 'pair'


def test_a_static_save_is_the_one_sprite_writers_new_file_layout(tmp_path):
    """No second writer: the static save writes what AnimatedSprite writes for the same frame."""
    sprite = BitmappySprite(width=2, height=1, name='pair')
    sprite.pixels = [(255, 0, 0), (0, 0, 255)]
    saved_path = tmp_path / 'pair.toml'
    same_frame = SpriteFrame(pygame.Surface((2, 1), pygame.SRCALPHA))
    same_frame.set_pixel_data(sprite.pixels)
    same_sprite = AnimatedSprite(groups=None)
    same_sprite.add_animation('pair', [same_frame])
    same_sprite.name = 'pair'

    sprite._save_static_only(str(saved_path))

    assert saved_path.read_text(encoding='utf-8') == sprite_to_text(sprite=same_sprite)


def test_a_static_save_over_an_existing_file_keeps_its_comments(tmp_path):
    """Saving over a commented file edits it: the comments survive, the pixels change."""
    sprite = BitmappySprite(width=2, height=1, name='pair')
    sprite.pixels = [(255, 0, 0), (0, 0, 255)]
    saved_path = tmp_path / 'pair.toml'
    sprite._save_static_only(str(saved_path))
    commented = '# A pair of pixels\n' + saved_path.read_text(encoding='utf-8').replace(
        '[colors]', '# Red, then blue\n[colors]', 1
    )
    saved_path.write_text(commented, encoding='utf-8')
    sprite.pixels = [(0, 0, 255), (255, 0, 0)]

    sprite._save_static_only(str(saved_path))

    saved = saved_path.read_text(encoding='utf-8')
    assert saved.startswith('# A pair of pixels\n[glitchygames]\n')
    assert '# Red, then blue\n[colors]' in saved
    reloaded = BitmappySprite(x=0, y=0, filename=str(saved_path))
    assert reloaded.pixels == [(0, 0, 255), (255, 0, 0)]


def test_the_static_loaders_read_a_version_zero_file_and_refuse_a_newer_one(tmp_path):
    """No header is version 0 and loads; a newer version is refused naming the file."""
    body = (
        '[sprite]\nname = "tiny"\npixels = """\nA\n"""\n\n'
        '[colors."A"]\nred = 255\ngreen = 0\nblue = 0\n'
    )
    old_path = tmp_path / 'old.toml'
    old_path.write_text(body, encoding='utf-8')
    future_path = tmp_path / 'future.toml'
    future_path.write_text(
        '[glitchygames]\nkind = "sprite"\nversion = 3\n\n' + body, encoding='utf-8'
    )

    assert BitmappySprite().inflate_from_file(str(old_path))['name'] == 'tiny'
    with pytest.raises(ValueError, match=r'future\.toml: version 3 is newer than this engine'):
        BitmappySprite().inflate_from_file(str(future_path))
    with pytest.raises(ValueError, match=r'future\.toml: version 3 is newer than this engine'):
        BitmappySprite()._load_static_toml(str(future_path))


@pytest.mark.expected_log('WARNING', 'game.sprites', 'repaired on load', count=2)
def test_the_static_loaders_repair_a_missing_key_and_log_it(tmp_path, caplog):
    """A version 2 file without [colors."█"] loads, as AnimatedSprite's load repairs it, logged."""
    path = tmp_path / 'gem.toml'
    path.write_text(
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        '[sprite]\nname = "gem"\npixels = """\nA█\n"""\n\n'
        '[colors."A"]\nred = 255\ngreen = 0\nblue = 0\n',
        encoding='utf-8',
    )

    with caplog.at_level(logging.WARNING):
        assert BitmappySprite().inflate_from_file(str(path))['name'] == 'gem'
        BitmappySprite()._load_static_toml(str(path))

    repairs = [
        record.getMessage()
        for record in caplog.records
        if 'no [colors."█"]: declared the transparency key' in record.getMessage()
    ]
    assert len(repairs) == 2


def test_the_ascii_view_of_a_file_refuses_a_header_it_cannot_read(tmp_path):
    """Rendering a file as text goes through the same header check."""
    path = tmp_path / 'sound.toml'
    path.write_text('[glitchygames]\nkind = "sounds"\nversion = 1\n', encoding='utf-8')

    with pytest.raises(ValueError, match="kind must be 'sprite'"):
        BitmappySprite()._render_file_str(str(path))


class TestStaticSaveIsWholeOrNothing:
    """An interrupted save leaves the earlier file as it was.

    bugs/2026-11-21-sprite-saves-are-not-atomic.md
    """

    def test_a_save_stopped_part_way_leaves_the_earlier_file_whole(self, tmp_path, mocker):
        sprite_path = tmp_path / 'two_colors.toml'
        sprite_path.write_text(
            '[sprite]\nname = "two_colors"\npixels = """\nRG\nGR\n"""\n'
            '[colors.R]\nred = 255\ngreen = 0\nblue = 0\n'
            '[colors.G]\nred = 0\ngreen = 255\nblue = 0\n',
            encoding='utf-8',
        )
        sprite = BitmappySprite(x=0, y=0, filename=str(sprite_path))
        save_path = tmp_path / 'saved.toml'
        save_path.write_text('the earlier file, whole\n', encoding='utf-8')

        with (
            cut_writes_short(mocker=mocker, characters=10),
            pytest.raises(KeyboardInterrupt),
        ):
            sprite._save_static_only(str(save_path), 'toml')

        assert save_path.read_text(encoding='utf-8') == 'the earlier file, whole\n'
        assert sorted(path.name for path in tmp_path.iterdir()) == ['saved.toml', 'two_colors.toml']


class TestStaticFilesLoadWithEitherLineEnd:
    """A file with CRLF (Windows) or LF line ends loads the same, and saves with the OS's."""

    TEXT = (
        '[sprite]\nname = "two_colors"\npixels = """\nRG\nGR\n"""\n'
        '[colors.R]\nred = 255\ngreen = 0\nblue = 0\n'
        '[colors.G]\nred = 0\ngreen = 255\nblue = 0\n'
    )

    def _load(self, path, line_end):
        path.write_bytes(self.TEXT.replace('\n', line_end).encode('utf-8'))
        return BitmappySprite(x=0, y=0, filename=str(path))

    @pytest.mark.parametrize('line_end', ['\r\n', '\r'], ids=['crlf', 'lone-cr'])
    def test_a_crlf_file_loads_the_same_pixels_as_an_lf_file(self, tmp_path, line_end):
        """Windows' CRLF and old Macs' lone CR are read as line feeds before parsing."""
        from_lf = self._load(tmp_path / 'lf.toml', '\n')
        from_crlf = self._load(tmp_path / 'crlf.toml', line_end)

        red, green = (255, 0, 0), (0, 255, 0)
        assert from_crlf.pixels == from_lf.pixels == [red, green, green, red]
        assert from_crlf.image.get_size() == from_lf.image.get_size() == (2, 2)

    @pytest.mark.parametrize('line_end', ['\r\n', '\r'], ids=['crlf', 'lone-cr'])
    def test_a_crlf_file_is_shown_as_an_lf_file_is(self, tmp_path, line_end):
        """The text rendering reads the file through the same line-feed step."""
        sprite = self._load(tmp_path / 'lf.toml', '\n')
        (tmp_path / 'crlf.toml').write_bytes(self.TEXT.replace('\n', line_end).encode('utf-8'))

        shown_lf = sprite._render_file_str(str(tmp_path / 'lf.toml'))
        shown_crlf = sprite._render_file_str(str(tmp_path / 'crlf.toml'))

        assert shown_crlf == shown_lf

    def test_a_crlf_file_saves_again_with_the_os_line_ends(self, tmp_path):
        lf_saved = tmp_path / 'from_lf.toml'
        crlf_saved = tmp_path / 'from_crlf.toml'

        self._load(tmp_path / 'lf.toml', '\n')._save_static_only(str(lf_saved), 'toml')
        self._load(tmp_path / 'crlf.toml', '\r\n')._save_static_only(str(crlf_saved), 'toml')

        text = crlf_saved.read_bytes().decode('utf-8').replace('\r\n', '\n')
        assert crlf_saved.read_bytes() == lf_saved.read_bytes()
        assert crlf_saved.read_bytes() == text.replace('\n', os.linesep).encode('utf-8')

    def test_a_crlf_file_saved_and_loaded_again_has_the_same_sprite(self, tmp_path):
        """What is in memory never carries a file's line ends, through any round trip."""
        saved_path = tmp_path / 'saved.toml'
        from_lf = self._load(tmp_path / 'lf.toml', '\n')
        from_crlf = self._load(tmp_path / 'crlf.toml', '\r\n')

        from_crlf._save_static_only(str(saved_path), 'toml')
        reloaded = BitmappySprite(x=0, y=0, filename=str(saved_path))

        assert from_crlf.pixels == from_lf.pixels
        assert reloaded.pixels == from_lf.pixels


class TestALoadedSpriteSavesWhatItLoaded:
    """A BitmappySprite loaded from a file saves through the engine's one writer.

    bugs/2026-11-25-bitmappy-sprite-load-leaves-pixels-empty.md: the load never filled the
    pixels, so a save wrote solid magenta over the art, or was refused at 0x0.
    """

    # A comment, a translucent color and the key: everything a second writer used to drop
    TEXT = (
        '# Two colors and the key\n'
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        '[sprite]\nname = "pair"\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n'
        'pixels = """\nab█\nba█\n"""\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\nalpha = 128\n\n'
        '[colors."b"]\nred = 9\ngreen = 9\nblue = 9\n\n'
        '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n'
    )
    ANIMATED_TEXT = (
        '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
        '[sprite]\nname = "blink"\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n\n'
        '[[animation]]\nnamespace = "blink"\nframe_interval = 0.5\nloop = true\n\n'
        '[[animation.frame]]\nnamespace = "blink"\nframe_index = 0\npixels = """\nab\n"""\n\n'
        '[[animation.frame]]\nnamespace = "blink"\nframe_index = 1\npixels = """\nba\n"""\n\n'
        '[colors."a"]\nred = 1\ngreen = 2\nblue = 3\n\n'
        '[colors."b"]\nred = 9\ngreen = 9\nblue = 9\n\n'
        '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n'
    )

    @staticmethod
    def _load(path, text, **size):
        path.write_text(text, encoding='utf-8')
        return BitmappySprite(x=0, y=0, filename=str(path), **size)

    def test_the_load_fills_the_pixels_and_their_size(self, tmp_path):
        sprite = self._load(tmp_path / 'pair.toml', self.TEXT)

        assert (sprite.pixels_across, sprite.pixels_tall) == (3, 2)
        # The key loads as magenta at alpha 0, the only transparent form
        assert sprite.pixels == [
            (1, 2, 3, 128),
            (9, 9, 9, 255),
            (255, 0, 255, 0),
            (9, 9, 9, 255),
            (1, 2, 3, 128),
            (255, 0, 255, 0),
        ]

    @pytest.mark.parametrize(
        'size',
        [
            {},
            # A zero size is refused, each side by name, and the loaded file still wins
            pytest.param(
                {'width': 0, 'height': 0},
                marks=[
                    pytest.mark.expected_log('ERROR', 'game.sprites', 'has 0 Width'),
                    pytest.mark.expected_log('ERROR', 'game.sprites', 'has 0 Height'),
                ],
            ),
            {'width': 2, 'height': 2},
        ],
    )
    def test_a_save_over_the_loaded_file_leaves_it_as_it_was(self, tmp_path, size):
        """Whatever size the caller gave, the file's own art, alpha, glyphs and comment stay."""
        path = tmp_path / 'pair.toml'
        sprite = self._load(path, self.TEXT, **size)

        sprite.save(str(path))

        assert path.read_text(encoding='utf-8') == self.TEXT

    def test_a_save_to_a_new_file_keeps_the_loaded_text(self, tmp_path):
        sprite = self._load(tmp_path / 'pair.toml', self.TEXT)
        new_path = tmp_path / 'copy.toml'

        sprite.save(str(new_path))

        assert new_path.read_text(encoding='utf-8') == self.TEXT

    def test_a_loaded_animated_file_saves_back_with_every_frame(self, tmp_path):
        path = tmp_path / 'blink.toml'
        sprite = self._load(path, self.ANIMATED_TEXT)

        sprite.save(str(path))

        assert path.read_text(encoding='utf-8') == self.ANIMATED_TEXT

    def test_an_edited_pixel_is_saved_and_the_rest_kept(self, tmp_path):
        path = tmp_path / 'pair.toml'
        sprite = self._load(path, self.TEXT)
        sprite.pixels[1] = (1, 2, 3, 128)

        sprite.save(str(path))

        saved = path.read_text(encoding='utf-8')
        assert saved == self.TEXT.replace('ab█\nba█', 'aa█\nba█')

    def test_a_renamed_sprite_saves_its_new_name(self, tmp_path):
        path = tmp_path / 'pair.toml'
        sprite = self._load(path, self.TEXT)
        sprite.name = 'twins'

        sprite.save(str(path))

        assert path.read_text(encoding='utf-8') == self.TEXT.replace('"pair"', '"twins"')

    def test_a_resized_frame_saves_and_the_other_frames_stay(self, tmp_path):
        path = tmp_path / 'blink.toml'
        sprite = self._load(path, self.ANIMATED_TEXT)
        sprite.pixels = [*sprite.pixels, sprite.pixels[0]]
        sprite.pixels_across = 3

        sprite.save(str(path))

        saved = path.read_text(encoding='utf-8')
        assert saved == self.ANIMATED_TEXT.replace('"""\nab\n"""', '"""\naba\n"""')

    @pytest.mark.expected_log('ERROR', 'game.sprites', 'Error in save')
    def test_pixels_that_do_not_fill_the_size_are_refused_and_the_file_kept(self, tmp_path):
        path = tmp_path / 'pair.toml'
        sprite = self._load(path, self.TEXT)
        del sprite.pixels[-1]

        with pytest.raises(ValueError, match=r'5 pixels for a 3x2 sprite'):
            sprite.save(str(path))

        assert path.read_text(encoding='utf-8') == self.TEXT


def test_a_sprite_built_in_code_saves_through_the_engines_writer(tmp_path):
    """No file behind it: the save is what AnimatedSprite writes for the same frame."""
    sprite = BitmappySprite(width=2, height=1, name='pair')
    sprite.pixels = [(255, 0, 0), (0, 0, 255, 128)]
    path = tmp_path / 'pair.toml'

    sprite.save(str(path))

    reloaded = BitmappySprite(x=0, y=0, filename=str(path))
    assert reloaded.name == 'pair'
    assert reloaded.pixels == [(255, 0, 0, 255), (0, 0, 255, 128)]


def test_an_empty_sprite_saves_a_file_that_loads_as_an_empty_sprite(tmp_path):
    """0x0, no pixels: the writer's empty file, not a refusal (the owner, 2026-11-25)."""
    sprite = BitmappySprite(width=2, height=1, name='nothing')
    sprite.pixels_across = sprite.pixels_tall = 0
    path = tmp_path / 'nothing.toml'

    sprite.save(str(path))

    reloaded = BitmappySprite(x=0, y=0, filename=str(path))
    assert reloaded._loaded_sprite is not None  # the factory opened it, not the fallback
    assert reloaded.name == 'nothing'
    assert (reloaded.pixels, reloaded.pixels_across, reloaded.pixels_tall) == ([], 0, 0)
    text = path.read_text(encoding='utf-8')
    reloaded.save(str(path))
    assert path.read_text(encoding='utf-8') == text


def test_pixels_drawn_into_a_loaded_empty_sprite_save_with_its_comments(tmp_path):
    """An empty file drawn into later keeps its text: the pixels join the loaded sprite."""
    path = tmp_path / 'nothing.toml'
    sprite = BitmappySprite(width=2, height=1, name='nothing')
    sprite.pixels_across = sprite.pixels_tall = 0
    sprite.save(str(path))
    path.write_text('# Drawn later\n' + path.read_text(encoding='utf-8'), encoding='utf-8')
    loaded = BitmappySprite(x=0, y=0, filename=str(path))
    loaded.pixels = [(1, 2, 3)]
    loaded.pixels_across = loaded.pixels_tall = 1

    loaded.save(str(path))

    saved = path.read_text(encoding='utf-8')
    assert saved.startswith('# Drawn later\n[glitchygames]\n')
    assert BitmappySprite(x=0, y=0, filename=str(path)).pixels == [(1, 2, 3)]


GLYPH_COLORS_CASES = {
    'rectangle': (['ab', 'ba'], {'a': (1, 2, 3), 'b': (4, 5, 6, 7)}),
    'ragged': (['abab', 'a', '', 'ba'], {'a': (1, 2, 3), 'b': (4, 5, 6)}),
    'non-ascii': (['\u2588\u00e9'], {'\u2588': (255, 0, 255, 0), '\u00e9': (9, 9, 9)}),
    'no-rows': ([], {'a': (1, 2, 3)}),
    'empty-rows': (['', ''], {'a': (1, 2, 3)}),
    'colors-as-lists': (['ab'], {'a': [1, 2, 3], 'b': [4, 5, 6]}),
}


class TestGlyphColorsReadsEachGlyphOnce:
    """The legacy color-list builder costs by its glyphs, not its pixels.

    The test gap: ``_glyph_colors`` tested each pixel's glyph in the color map and read it again,
    one pixel at a time, and no test counted the lookups or compared it with an independent loop.
    """

    @pytest.mark.parametrize('case_name', list(GLYPH_COLORS_CASES))
    def test_the_colors_are_the_per_pixel_loops(self, case_name):
        """The same colors row by row, whatever the rows hold, and no warning when none unknown."""
        rows, color_map = GLYPH_COLORS_CASES[case_name]
        expected, unknown_glyphs = glyph_colors_per_pixel(rows, color_map)
        assert not unknown_glyphs

        assert _glyph_colors(rows, color_map) == expected

    @pytest.mark.expected_log('WARNING', 'game.sprites', 'Pixel glyphs')
    def test_unknown_glyphs_are_the_key_and_warned_about_once(self, caplog):
        """Glyphs the palette lacks draw as the key and are named once, sorted."""
        rows, color_map = (['a?', '?z', '??'], {'a': (1, 2, 3)})
        expected, unknown_glyphs = glyph_colors_per_pixel(rows, color_map)

        with caplog.at_level(logging.WARNING, logger='game.sprites'):
            colors = _glyph_colors(rows, color_map)

        assert colors == expected
        assert unknown_glyphs == {'?', 'z'}
        warned = [record.getMessage() for record in caplog.records]
        message = (
            "Pixel glyphs ['?', 'z'] are not in the sprite's colors; "
            'drawing them transparent (the key)'
        )
        assert warned == [message]

    def test_asks_the_color_map_once_per_distinct_glyph(self):
        """Three glyphs in 2,304 pixels: three reads (the loop made 2,304 tests and reads)."""
        counting = CountingColorMap({'a': (1, 2, 3), 'b': (4, 5, 6), 'c': (7, 8, 9)})

        colors = _glyph_colors(['abc' * 16] * 48, counting)

        assert sum(len(row) for row in colors) == 48 * 48
        assert counting.lookups == 3

    def test_a_loaded_sprite_has_the_per_pixel_loops_pixels(self, tmp_path):
        """The static loader's pixel list is the glyphs' colors, row by row."""
        path = tmp_path / 'two_by_two.toml'
        path.write_text(
            '[sprite]\nname = "two_by_two"\npixels = """\nRG\nGR\n"""\n'
            '[colors.R]\nred = 255\ngreen = 0\nblue = 0\n'
            '[colors.G]\nred = 0\ngreen = 255\nblue = 0\n',
            encoding='utf-8',
        )

        data = BitmappySprite(x=0, y=0, filename=str(path))._sprite_data_from_toml_data(
            data=tomllib.loads(path.read_text(encoding='utf-8'))
        )

        assert data['pixels'] == [(255, 0, 0), (0, 255, 0), (0, 255, 0), (255, 0, 0)]
        assert (data['width'], data['height']) == (2, 2)
