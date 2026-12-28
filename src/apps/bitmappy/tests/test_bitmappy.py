"""Tests for bitmappy tool functionality and coverage."""

import logging
import tempfile
from pathlib import Path

import pydantic
import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import (
    make_frame_without_a_pixel_list,
    make_sprite_of_pixel_rows,
    open_sprite,
)
from src.apps.bitmappy.tests.running_editor_support import (
    UndoingEditor,
    running_editor_with_posted_input,
)
from src.apps.bitmappy.tests.training_library_support import (
    HAS_ALPHA_ANIMATED,
    HAS_ALPHA_STATIC,
    HAS_ALPHA_VERSION_ONE,
    OPAQUE_MAGENTA_COLOR,
)

from bitmappy import editor as bitmappy
from bitmappy.ai_worker import (
    _initialize_ai_client,
    run_ai_worker,
)
from bitmappy.alpha import parse_toml_sprite_data
from bitmappy.constants import AI_TIMEOUT
from bitmappy.models import AIRequest
from bitmappy.pixel_sprite import BitmapPixelSprite
from bitmappy.scroll_arrow import ScrollArrowSprite
from bitmappy.sprite_inspection import (
    SPRITE_CONFIG_DIR,
    _get_sprite_color_count,
    _pixels_have_alpha,
    _process_config_file,
    _sprite_has_per_pixel_alpha,
    load_ai_training_data,
)
from bitmappy.training_library import (
    TrainingLibrary,
    ai_training_library,
    install_training_library,
)
from glitchygames.color import MAX_COLOR_CHANNEL_VALUE, RGBA_COMPONENT_COUNT, TRANSPARENCY_KEY_COLOR
from glitchygames.engine.game_engine import exit_on_signal
from glitchygames.exit_codes import ExitCode
from glitchygames.sprites import SpriteFactory
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.bitmappy_sprite import BitmappySprite
from glitchygames.sprites.file_format import detect_file_format
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.sprites.sprite_text import sprite_from_text

LOG = logging.getLogger('test.bitmappy_coverage')


class TestBitmappyFunctionality:
    """Test bitmappy module functionality."""

    def test_bitmappy_classes_exist(self):
        """Test that the editor's scene and sprite classes are importable from their modules."""
        from bitmappy.animated_canvas import AnimatedCanvasSprite
        from bitmappy.film_strip_sprite import FilmStripSprite

        for editor_class in (
            BitmapPixelSprite,
            FilmStripSprite,
            bitmappy.AnimatedCanvasSprite,
            bitmappy.BitmapEditorScene,
        ):
            assert isinstance(editor_class, type)
        # editor re-exports AnimatedCanvasSprite from its own module
        assert bitmappy.AnimatedCanvasSprite is AnimatedCanvasSprite

    def test_bitmappy_ai_classes(self):
        """Test bitmappy AI classes."""
        from bitmappy.models import AIRequest, AIResponse

        assert callable(AIRequest)
        assert callable(AIResponse)

    def test_bitmappy_sprite_inheritance(self):
        """Test that the editor's sprites are BitmappySprites and its scene is a Scene."""
        from bitmappy.film_strip_sprite import FilmStripSprite
        from glitchygames.scenes import Scene
        from glitchygames.sprites.bitmappy_sprite import BitmappySprite

        assert issubclass(BitmapPixelSprite, BitmappySprite)
        assert issubclass(FilmStripSprite, BitmappySprite)
        assert issubclass(bitmappy.AnimatedCanvasSprite, BitmappySprite)
        assert issubclass(BitmappySprite, pygame.sprite.DirtySprite)
        assert issubclass(bitmappy.BitmapEditorScene, Scene)

    def test_bitmappy_scene_inheritance(self):
        """Test bitmappy scene inheritance."""
        # Test that BitmapEditorScene exists and is callable
        assert callable(bitmappy.BitmapEditorScene)

    def test_bitmappy_module_imports(self):
        """Test bitmappy module imports."""
        # Test that bitmappy module exists and has expected attributes
        assert hasattr(bitmappy, '__file__')
        assert hasattr(bitmappy, '__name__')
        assert bitmappy.__name__ == 'bitmappy.editor'

    def test_bitmappy_module_structure(self):
        """Test bitmappy module structure."""
        # Test that module has expected attributes
        assert hasattr(bitmappy, '__file__')
        assert hasattr(bitmappy, '__name__')
        assert bitmappy.__name__ == 'bitmappy.editor'


@pytest.fixture(autouse=True)
def clear_pixel_cache():
    """Clear the BitmapPixelSprite PIXEL_CACHE before and after each test."""
    BitmapPixelSprite.PIXEL_CACHE.clear()
    yield
    BitmapPixelSprite.PIXEL_CACHE.clear()


@pytest.fixture
def mock_groups():
    """Create a mock LayeredDirty group for sprite initialization."""
    return pygame.sprite.LayeredDirty()


@pytest.fixture
def mock_logger():
    """Create a logger for testing AI-related functions."""
    return logging.getLogger('test.ai_functions')


# ---------------------------------------------------------------------------
# TestSpriteHasPerPixelAlpha
# ---------------------------------------------------------------------------


class TestSpriteHasPerPixelAlpha:
    """Tests for _sprite_has_per_pixel_alpha function, on real animated sprites."""

    def test_a_new_sprite_has_no_alpha(self):
        """A real AnimatedSprite starts with no animations: no pixel has alpha."""
        assert _sprite_has_per_pixel_alpha(AnimatedSprite()) is False

    def test_empty_animations(self):
        """Sprite with empty animations returns False."""
        assert _sprite_has_per_pixel_alpha(make_sprite_of_pixel_rows(animations={})) is False

    def test_rgb_pixels_only(self):
        """All RGB pixels (no alpha component) should return False."""
        sprite = make_sprite_of_pixel_rows(
            animations={'idle': [[(255, 0, 0), (0, 255, 0), (0, 0, 255)]]}
        )
        assert _sprite_has_per_pixel_alpha(sprite) is False

    def test_rgba_pixels_all_opaque(self):
        """All RGBA pixels with alpha=255 should return False."""
        sprite = make_sprite_of_pixel_rows(
            animations={'idle': [[(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)]]}
        )
        assert _sprite_has_per_pixel_alpha(sprite) is False

    def test_rgba_pixel_with_non_opaque_alpha(self):
        """RGBA pixel with alpha != 255 should return True."""
        sprite = make_sprite_of_pixel_rows(
            animations={'idle': [[(255, 0, 0, 255), (0, 255, 0, 128), (0, 0, 255, 255)]]}
        )
        assert _sprite_has_per_pixel_alpha(sprite) is True

    def test_alpha_zero_detected(self):
        """RGBA pixel with alpha=0 (fully transparent) should return True."""
        sprite = make_sprite_of_pixel_rows(animations={'default': [[(0, 0, 0, 0)]]})
        assert _sprite_has_per_pixel_alpha(sprite) is True

    def test_multiple_animations_second_has_alpha(self):
        """Alpha in a second animation should still be detected."""
        sprite = make_sprite_of_pixel_rows(
            animations={'idle': [[(255, 0, 0, 255)]], 'walk': [[(0, 0, 0, 100)]]}
        )
        assert _sprite_has_per_pixel_alpha(sprite) is True

    def test_multiple_frames_last_has_alpha(self):
        """Alpha in a later frame should still be detected."""
        sprite = make_sprite_of_pixel_rows(
            animations={'idle': [[(255, 0, 0, 255)], [(0, 0, 0, 50)]]}
        )
        assert _sprite_has_per_pixel_alpha(sprite) is True


# ---------------------------------------------------------------------------
# TestPixelsHaveAlpha
# ---------------------------------------------------------------------------


class TestPixelsHaveAlpha:
    """Tests for _pixels_have_alpha function."""

    def test_empty_pixel_list(self):
        """Empty list returns False."""
        assert _pixels_have_alpha([]) is False

    def test_rgb_pixels_no_alpha(self):
        """RGB-only pixels return False."""
        pixels = [(255, 0, 0), (0, 255, 0)]
        assert _pixels_have_alpha(pixels) is False

    def test_rgba_all_opaque(self):
        """All-opaque RGBA pixels return False."""
        pixels = [(255, 0, 0, 255), (0, 255, 0, 255)]
        assert _pixels_have_alpha(pixels) is False

    def test_rgba_with_transparency(self):
        """Non-opaque RGBA pixel returns True."""
        pixels = [(255, 0, 0, 255), (0, 255, 0, 127)]
        assert _pixels_have_alpha(pixels) is True

    def test_single_fully_transparent_pixel(self):
        """Single pixel with alpha=0 returns True."""
        pixels = [(0, 0, 0, 0)]
        assert _pixels_have_alpha(pixels) is True

    def test_mixed_rgb_and_rgba(self):
        """Mix of RGB and RGBA pixels, only RGBA checked for alpha."""
        pixels = [(255, 0, 0), (0, 0, 0, 200)]
        assert _pixels_have_alpha(pixels) is True

    def test_alpha_254_detected(self):
        """Alpha=254 (just below opaque) returns True."""
        pixels = [(100, 100, 100, 254)]
        assert _pixels_have_alpha(pixels) is True


class TestTheLoadedSpriteSummary:
    """The summary logged for each sprite read: its visible colors and its kind of alpha."""

    @staticmethod
    def test_a_translucent_sprite_reports_per_pixel_alpha_and_its_colors(tmp_path, caplog):
        """Two visible colors, one translucent, on the transparency key: 2 colors, per-pixel."""
        sprite_file = tmp_path / 'translucent.toml'
        sprite_file.write_text(
            '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
            '[sprite]\nname = "translucent"\npixels = """\n#o█\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
            '[colors."o"]\nred = 200\ngreen = 100\nblue = 50\nalpha = 128\n\n'
            '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n',
            encoding='utf-8',
        )

        with caplog.at_level(logging.DEBUG, logger='game.tools.bitmappy'):
            assert _process_config_file(sprite_file) is not None

        assert 'Colors: 2, Alpha: per-pixel' in caplog.text

    @staticmethod
    def test_an_opaque_sprite_reports_indexed_alpha(tmp_path, caplog):
        """Opaque colors only: indexed."""
        sprite_file = tmp_path / 'opaque.toml'
        sprite_file.write_text(
            '[glitchygames]\nkind = "sprite"\nversion = 2\n\n'
            '[sprite]\nname = "opaque"\npixels = """\n#.\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
            '[colors."."]\nred = 255\ngreen = 255\nblue = 255\n\n'
            '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n',
            encoding='utf-8',
        )

        with caplog.at_level(logging.DEBUG, logger='game.tools.bitmappy'):
            assert _process_config_file(sprite_file) is not None

        assert 'Colors: 2, Alpha: indexed' in caplog.text


# ---------------------------------------------------------------------------
# TestGetSpriteColorCount
# ---------------------------------------------------------------------------


class TestGetSpriteColorCount:
    """_get_sprite_color_count counts the distinct colors a sprite's visible pixels draw."""

    @staticmethod
    def test_an_animated_sprite_counts_every_frame_and_not_the_key():
        """Black and translucent orange over two frames, and the key: 2 colors."""
        sprite = sprite_from_text(
            text=(
                '[glitchygames]\nkind = "sprite"\nversion = 2\n\n[sprite]\nname = "two"\n\n'
                '[[animation]]\nnamespace = "idle"\nframe_interval = 0.5\nloop = true\n\n'
                '[[animation.frame]]\nnamespace = "idle"\nframe_index = 0\n'
                'pixels = """\n#█\n"""\n\n'
                '[[animation.frame]]\nnamespace = "idle"\nframe_index = 1\n'
                'pixels = """\n#o\n"""\n\n'
                '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
                '[colors."o"]\nred = 200\ngreen = 100\nblue = 50\nalpha = 128\n\n'
                '[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n'
            ),
            source_name='two',
        )

        assert _get_sprite_color_count(sprite) == 2

    @staticmethod
    def test_a_static_sprite_counts_its_pixels():
        """A BitmappySprite keeps no color map: its pixels are counted, a hidden one not."""
        sprite = BitmappySprite(width=3, height=1)
        sprite.pixels = [(0, 0, 0, 255), (0, 0, 0, 255), (255, 0, 255, 0)]

        assert _get_sprite_color_count(sprite) == 1


# ---------------------------------------------------------------------------
# TestDetectFileFormat
# ---------------------------------------------------------------------------


class TestDetectFileFormat:
    """Tests for detect_file_format function."""

    def test_toml_extension(self):
        """TOML files return 'toml'."""
        assert detect_file_format('sprite.toml') == 'toml'

    def test_toml_extension_uppercase(self):
        """TOML extension is case-insensitive."""
        assert detect_file_format('SPRITE.TOML') == 'toml'

    def test_no_extension(self):
        """File with no extension defaults to 'toml'."""
        assert detect_file_format('spritefile') == 'toml'

    def test_unsupported_extension_raises(self):
        """Unsupported file extension raises ValueError."""
        with pytest.raises(ValueError, match='Unsupported file format'):
            detect_file_format('sprite.yaml')

    def test_unsupported_ini_raises(self):
        """INI extension (removed support) raises ValueError."""
        with pytest.raises(ValueError, match='Unsupported file format'):
            detect_file_format('sprite.ini')

    def test_unsupported_json_raises(self):
        """JSON extension raises ValueError."""
        with pytest.raises(ValueError, match='Unsupported file format'):
            detect_file_format('sprite.json')

    def test_toml_with_path(self):
        """Full path with .toml extension works."""
        assert detect_file_format('/some/path/to/sprite.toml') == 'toml'

    def test_empty_extension_after_dot(self):
        """File ending with dot has empty extension, defaults to toml."""
        # Path('.test.').suffix returns '' so this should default to 'toml'
        assert detect_file_format('myfile.') == 'toml'


# ---------------------------------------------------------------------------
# TestParseTomlSpriteData
# ---------------------------------------------------------------------------


class TestParseTomlSpriteData:
    """Tests for parse_toml_sprite_data function."""

    @pytest.mark.parametrize('line_end', ['\r\n', '\r'], ids=['crlf', 'lone-cr'])
    def test_a_crlf_file_parses_as_an_lf_file(self, tmp_path, line_end):
        """Windows' CRLF and old Macs' lone CR are read as line feeds before parsing."""
        text = (
            '[sprite]\nname = "test"\npixels = """\n##\n##\n"""\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n'
        )
        lf_path = tmp_path / 'lf.toml'
        lf_path.write_bytes(text.encode('utf-8'))
        other_path = tmp_path / 'other.toml'
        other_path.write_bytes(text.replace('\n', line_end).encode('utf-8'))

        assert parse_toml_sprite_data(other_path) == parse_toml_sprite_data(lf_path)

    def test_parse_static_sprite(self):
        """Parses a simple static sprite TOML file."""
        toml_content = b"""
[sprite]
name = "test"
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 0
green = 0
blue = 0
"""
        with tempfile.NamedTemporaryFile(suffix='.toml', delete=False) as temp_file:
            temp_file.write(toml_content)
            temp_file.flush()
            _config_data, sprite_data = parse_toml_sprite_data(Path(temp_file.name))

        assert sprite_data['name'] == 'test'
        assert sprite_data['sprite_type'] == 'static'
        assert 'pixels' in sprite_data
        Path(temp_file.name).unlink()

    def test_a_sprite_file_this_engine_cannot_read_is_refused_naming_the_file(self, tmp_path):
        """The header is read first: a newer version says to update glitchygames."""
        path = tmp_path / 'future.toml'
        path.write_text(
            '[glitchygames]\nkind = "sprite"\nversion = 3\n\n[sprite]\nname = "x"\n',
            encoding='utf-8',
        )

        with pytest.raises(ValueError, match=r'future\.toml: version 3 is newer than this engine'):
            parse_toml_sprite_data(path)

    def test_a_version_one_file_reads_like_a_version_zero_file(self, tmp_path):
        """The header is not part of the sprite data the AI examples are built from."""
        path = tmp_path / 'headed.toml'
        path.write_text(
            '[glitchygames]\nkind = "sprite"\nversion = 1\n\n[sprite]\nname = "x"\npixels = "#"\n',
            encoding='utf-8',
        )

        _config_data, sprite_data = parse_toml_sprite_data(path)

        assert sprite_data['name'] == 'x'
        assert sprite_data['sprite_type'] == 'static'

    def test_parse_animated_sprite(self):
        """Parses a TOML file with animation data."""
        toml_content = b"""
[sprite]
name = "animated_test"

[[animation]]
namespace = "idle"

[[animation.frame]]
pixels = \"\"\"
##
##
\"\"\"
"""
        with tempfile.NamedTemporaryFile(suffix='.toml', delete=False) as temp_file:
            temp_file.write(toml_content)
            temp_file.flush()
            _config_data, sprite_data = parse_toml_sprite_data(Path(temp_file.name))

        assert sprite_data['name'] == 'animated_test'
        assert sprite_data['sprite_type'] == 'animated'
        assert 'animations' in sprite_data
        Path(temp_file.name).unlink()

    def test_parse_sprite_with_alpha(self):
        """Detects alpha channel in TOML sprite data."""
        toml_content = b"""
[sprite]
name = "alpha_test"
pixels = \"\"\"
#.
.#
\"\"\"

[colors."#"]
red = 255
green = 0
blue = 0
alpha = 128

[colors."."]
red = 0
green = 0
blue = 0
"""
        with tempfile.NamedTemporaryFile(suffix='.toml', delete=False) as temp_file:
            temp_file.write(toml_content)
            temp_file.flush()
            _config_data, sprite_data = parse_toml_sprite_data(Path(temp_file.name))

        assert sprite_data['has_alpha'] is True
        Path(temp_file.name).unlink()

    @pytest.mark.parametrize(
        ('text', 'expected'),
        [
            (HAS_ALPHA_STATIC.format(colors=''), False),
            (HAS_ALPHA_STATIC.format(colors=OPAQUE_MAGENTA_COLOR), False),
            (HAS_ALPHA_STATIC.format(colors='[colors."a"]\nred = 10\nalpha = 128\n'), True),
            (HAS_ALPHA_STATIC.format(colors='[colors."a"]\nred = 10\nalpha = 0\n'), True),
            (HAS_ALPHA_ANIMATED.format(colors=''), False),
            (HAS_ALPHA_ANIMATED.format(colors='[colors."a"]\nred = 10\nalpha = 137\n'), True),
            (HAS_ALPHA_VERSION_ONE.format(colors=''), False),
            (HAS_ALPHA_VERSION_ONE.format(colors='[colors."a"]\nred = 10\nalpha = 128\n'), True),
        ],
        ids=[
            'only the key',
            'opaque magenta is a color',
            'a translucent color',
            'a glyph other than the key at alpha 0',
            'animated, only the key',
            'animated, a translucent color',
            'version 1, its magenta key',
            'version 1, a translucent color',
        ],
    )
    def test_has_alpha_means_a_color_other_than_the_key_is_not_opaque(
        self, tmp_path, text, expected
    ):
        """The key alone, every sprite's since version 2, is not alpha; static or animated."""
        path = tmp_path / 'example.toml'
        path.write_text(text, encoding='utf-8')

        _config_data, sprite_data = parse_toml_sprite_data(path)

        assert sprite_data['has_alpha'] is expected

    def test_parse_missing_sprite_section(self):
        """TOML without [sprite] section still parses."""
        toml_content = b"""
[colors."#"]
red = 0
green = 0
blue = 0
"""
        with tempfile.NamedTemporaryFile(suffix='.toml', delete=False) as temp_file:
            temp_file.write(toml_content)
            temp_file.flush()
            _config_data, sprite_data = parse_toml_sprite_data(Path(temp_file.name))

        assert sprite_data['name'] == 'Unknown'
        assert sprite_data['sprite_type'] == 'static'
        Path(temp_file.name).unlink()

    def test_parse_nonexistent_file_raises(self):
        """Non-existent file raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            parse_toml_sprite_data(Path('/nonexistent/file.toml'))


# ---------------------------------------------------------------------------
# TestProcessConfigFile
# ---------------------------------------------------------------------------


class TestProcessConfigFile:
    """Tests for _process_config_file function."""

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy', '[Errno 2] No such file or directory'
    )
    def test_file_not_found_handled(self):
        """A missing file gives no example."""
        assert _process_config_file(Path('/nonexistent/sprite.toml')) is None

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        'Could not create colorized output for training_test.toml: mocked',
    )
    def test_valid_toml_file_becomes_an_example(self, mocker, tmp_path):
        """A valid TOML sprite file is read as one example, named from the file."""
        sprite_file = tmp_path / 'training_test.toml'
        sprite_file.write_text(
            '[sprite]\nname = "training_test"\npixels = """\n##\n##\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n',
            encoding='utf-8',
        )
        # The colorized log's sprite load is not what this checks
        mocker.patch(
            'bitmappy.sprite_inspection.SpriteFactory.load_sprite',
            side_effect=ValueError('mocked'),
        )

        example = _process_config_file(sprite_file)

        assert example is not None
        assert example['name'] == 'training_test'
        assert example['format'] == 'toml'

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        'Could not create colorized output for vanishing.toml: gone',
    )
    def test_file_vanishing_before_the_colorized_output_keeps_the_example(
        self,
        mocker,
        tmp_path,
        caplog,
    ):
        """A file gone between the parse and the sprite load only loses the colorized log."""
        sprite_file = tmp_path / 'vanishing.toml'
        sprite_file.write_text(
            '[sprite]\nname = "vanishing"\npixels = """\n##\n"""\n\n'
            '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n',
            encoding='utf-8',
        )
        mocker.patch(
            'bitmappy.sprite_inspection.SpriteFactory.load_sprite',
            side_effect=FileNotFoundError('gone'),
        )

        example = _process_config_file(sprite_file)

        assert example is not None
        assert example['name'] == 'vanishing'
        assert 'Could not create colorized output for vanishing.toml: gone' in caplog.text

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'Error loading sprite config')
    def test_malformed_file_gives_no_example(self, mocker, tmp_path, caplog):
        """A file that is not valid TOML is skipped with a warning."""
        sprite_file = tmp_path / 'broken.toml'
        sprite_file.write_text('[sprite\nname = ', encoding='utf-8')
        load_sprite = mocker.patch(
            'bitmappy.sprite_inspection.SpriteFactory.load_sprite',
        )

        assert _process_config_file(sprite_file) is None
        assert 'Error loading sprite config' in caplog.text
        assert load_sprite.call_count == 0


# ---------------------------------------------------------------------------
# TestLoadAiTrainingData
# ---------------------------------------------------------------------------

BLOCK_SPRITE_TOML = (
    '[sprite]\nname = "block"\npixels = """\n##\n##\n"""\n\n'
    '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n'
)


class TestLoadAiTrainingData:
    """Tests for load_ai_training_data function: one frozen library, installed once."""

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'Sprite config directory not found')
    def test_missing_directory_installs_an_empty_library(self, mocker):
        """No sprite directory: an empty library with no format is installed."""
        mocker.patch(
            'bitmappy.sprite_inspection.SPRITE_CONFIG_DIR',
            Path('/nonexistent/directory'),
        )

        library = load_ai_training_data()

        assert library.examples == ()
        assert library.training_format is None
        assert ai_training_library() is library

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'No sprite config files found')
    def test_empty_directory_installs_an_empty_library(self, mocker, tmp_path):
        """A directory without sprite files gives no examples and no format."""
        mocker.patch('bitmappy.sprite_inspection.SPRITE_CONFIG_DIR', tmp_path)

        library = load_ai_training_data()

        assert library.examples == ()
        assert library.training_format is None

    def test_toml_files_in_the_directory_become_training_data(self, mocker, tmp_path, caplog):
        """Each TOML sprite in the directory is loaded, logged and added as an example."""
        (tmp_path / 'block.toml').write_text(BLOCK_SPRITE_TOML, encoding='utf-8')
        mocker.patch('bitmappy.sprite_inspection.SPRITE_CONFIG_DIR', tmp_path)

        with caplog.at_level(logging.INFO, logger='game.tools.bitmappy'):
            library = load_ai_training_data()

        assert library.training_format == 'toml'
        assert [example['name'] for example in library.examples] == ['block']
        messages = [record.getMessage() for record in caplog.records]
        assert 'Found 1 TOML sprite config files' in messages
        assert any(
            message.startswith('Loaded "block" (filename: block.toml') for message in messages
        )
        assert 'Total AI training data loaded: 1 sprites' in messages

    def test_a_read_before_the_first_load_sees_the_empty_library(self):
        """Until a load installs one, readers get an empty library with no format."""
        library = ai_training_library()

        assert library.examples == ()
        assert library.training_format is None

    def test_a_second_load_is_ignored(self, mocker, tmp_path):
        """The second load returns the first library and reads no file: no duplicates."""
        (tmp_path / 'block.toml').write_text(BLOCK_SPRITE_TOML, encoding='utf-8')
        mocker.patch('bitmappy.sprite_inspection.SPRITE_CONFIG_DIR', tmp_path)
        first = load_ai_training_data()
        (tmp_path / 'another.toml').write_text(
            BLOCK_SPRITE_TOML.replace('block', 'another'), encoding='utf-8'
        )

        second = load_ai_training_data()

        assert second is first
        assert ai_training_library() is first
        assert [example['name'] for example in second.examples] == ['block']

    def test_a_second_install_returns_the_first_library_and_changes_nothing(self):
        """install_training_library keeps the first library: the later one is never installed."""
        first = TrainingLibrary.of(examples=[{'name': 'first'}], training_format='toml')
        later = TrainingLibrary.of(examples=[{'name': 'later'}], training_format=None)

        assert install_training_library(library=first) is first
        assert install_training_library(library=later) is first
        assert ai_training_library() is first

    def test_the_library_cannot_be_changed(self, mocker, tmp_path):
        """Its fields, its examples and what they hold all refuse a write."""
        (tmp_path / 'block.toml').write_text(BLOCK_SPRITE_TOML, encoding='utf-8')
        mocker.patch('bitmappy.sprite_inspection.SPRITE_CONFIG_DIR', tmp_path)
        library = load_ai_training_data()
        example = library.examples[0]

        with pytest.raises(pydantic.ValidationError, match='frozen'):
            library.training_format = None  # pyright: ignore[reportAttributeAccessIssue] # ty: ignore[invalid-assignment]
        with pytest.raises(TypeError):
            example['name'] = 'renamed'  # pyright: ignore[reportIndexIssue] # ty: ignore[invalid-assignment]
        with pytest.raises(TypeError):
            example['colors']['#'] = {}  # pyright: ignore[reportIndexIssue]
        with pytest.raises(AttributeError):
            library.examples.append(example)  # pyright: ignore[reportAttributeAccessIssue] # ty: ignore[missing-attribute]
        assert [item['name'] for item in library.examples] == ['block']

    def test_readers_get_writable_copies(self, mocker, tmp_path):
        """examples_as_dicts copies: a reader changing its copy leaves the library as it was."""
        (tmp_path / 'block.toml').write_text(BLOCK_SPRITE_TOML, encoding='utf-8')
        mocker.patch('bitmappy.sprite_inspection.SPRITE_CONFIG_DIR', tmp_path)
        library = load_ai_training_data()

        copies = library.examples_as_dicts()
        copies[0]['name'] = 'selected_frame'
        copies[0]['colors']['#'] = {}

        assert library.examples[0]['name'] == 'block'
        # The color as the file has it
        assert dict(library.examples[0]['colors']['#']) == {'red': 0, 'green': 0, 'blue': 0}

    def test_every_shipped_example_loads_with_has_alpha_as_its_frames_draw(self):
        """The packaged library: no file is lost, and has_alpha matches the drawn pixels.

        Has alpha means some pixel is translucent (alpha 1-254) or invisible without being the
        transparency key; the key, which every sprite declares since version 2, is not alpha.
        The pixels come from the engine's own load, not from the colors has_alpha is read from.
        """
        sprite_files = sorted(SPRITE_CONFIG_DIR.glob('*.toml'))

        library = load_ai_training_data()

        assert len(library.examples) == len(sprite_files)
        for sprite_file, example in zip(sprite_files, library.examples, strict=True):
            sprite = SpriteFactory.load_sprite(filename=str(sprite_file))
            draws_alpha = any(
                pixel != TRANSPARENCY_KEY_COLOR
                and len(pixel) == RGBA_COMPONENT_COUNT
                and pixel[3] != MAX_COLOR_CHANNEL_VALUE
                for frames in sprite.animations.values()
                for frame in frames
                for pixel in frame.read_only_pixels
            )
            assert example['has_alpha'] is draws_alpha, sprite_file.name

    def test_a_library_refuses_examples_that_are_not_frozen(self):
        """Built directly, a library refuses plain dicts: only TrainingLibrary.of freezes them."""
        with pytest.raises(pydantic.ValidationError, match='instance of mappingproxy'):
            TrainingLibrary(examples=({'name': 'plain'},))


# ---------------------------------------------------------------------------
# TestInitializeAiClient
# ---------------------------------------------------------------------------


class TestInitializeAiClient:
    """Tests for _initialize_ai_client function."""

    def test_service_not_installed(self, mock_logger, mocker):
        """Returns None when the local AI service is not installed."""
        from glitchygames.ai.local_service import LocalAIServiceNotInstalledError

        mocker.patch(
            'glitchygames.ai.local_service.create_chat_client',
            side_effect=LocalAIServiceNotInstalledError('not installed'),
        )
        result = _initialize_ai_client(mock_logger)
        assert result is None

    def test_service_installed(self, mock_logger, mocker):
        """Returns the local service's client when it is installed."""
        mock_client = mocker.MagicMock()
        mocker.patch('glitchygames.ai.local_service.create_chat_client', return_value=mock_client)
        result = _initialize_ai_client(mock_logger)
        assert result == mock_client

    def test_client_gets_explicit_timeout(self, mock_logger, mocker):
        """The client is created with AI_TIMEOUT so large non-streaming requests are allowed."""
        create_chat_client = mocker.patch(
            'glitchygames.ai.local_service.create_chat_client',
            return_value=mocker.MagicMock(),
        )

        _initialize_ai_client(mock_logger)

        create_chat_client.assert_called_once_with(timeout_seconds=AI_TIMEOUT)


# ---------------------------------------------------------------------------
# TestAiWorker
# ---------------------------------------------------------------------------


class TestAiWorker:
    """Tests for run_ai_worker function error paths."""

    def test_shutdown_signal(self, mocker):
        """Worker exits cleanly on None shutdown signal."""
        mocker.patch('bitmappy.ai_worker._setup_ai_worker_logging')
        mocker.patch(
            'bitmappy.ai_worker._initialize_ai_client',
            return_value=mocker.MagicMock(),
        )
        request_queue = mocker.MagicMock()
        response_queue = mocker.MagicMock()
        # First call returns None (shutdown signal)
        request_queue.get.return_value = None
        run_ai_worker(request_queue, response_queue)
        # Should have exited without putting anything on response queue
        response_queue.put.assert_not_called()

    def test_processing_error_sends_error_response(self, mocker):
        """Processing error sends error response back."""
        mocker.patch('bitmappy.ai_worker._setup_ai_worker_logging')
        mocker.patch(
            'bitmappy.ai_worker._initialize_ai_client',
            return_value=mocker.MagicMock(),
        )
        mocker.patch(
            'bitmappy.ai_worker._process_ai_request',
            side_effect=ValueError('test error'),
        )
        request_queue = mocker.MagicMock()
        response_queue = mocker.MagicMock()
        test_request = AIRequest(
            prompt='test',
            request_id='req1',
            messages=[{'role': 'user', 'content': 'test'}],
        )
        # First call returns request, second returns None
        request_queue.get.side_effect = [test_request, None]
        run_ai_worker(request_queue, response_queue)
        # Should have sent an error response
        response_queue.put.assert_called_once()
        call_args = response_queue.put.call_args[0][0]
        assert call_args[0] == 'req1'
        assert call_args[1].error is not None

    def test_import_error_raised(self, mocker):
        """ImportError is re-raised from worker."""
        mocker.patch('bitmappy.ai_worker._setup_ai_worker_logging')
        mocker.patch(
            'bitmappy.ai_worker._initialize_ai_client',
            side_effect=ImportError('no tenacity'),
        )
        request_queue = mocker.MagicMock()
        response_queue = mocker.MagicMock()
        with pytest.raises(ImportError):
            run_ai_worker(request_queue, response_queue)


# ---------------------------------------------------------------------------
# TestAiWorkerShutdown
# ---------------------------------------------------------------------------


class TestAiWorkerShutdown:
    """A signal, like a normal quit, shuts the AI worker down gracefully."""

    @staticmethod
    def _manager_with_worker(mocker, *, worker_exits: bool):
        from bitmappy.ai_manager import AIManager

        manager = AIManager(editor=mocker.Mock())
        shutdown_steps = mocker.Mock()
        manager.ai_request_queue = shutdown_steps.request_queue
        manager.ai_response_queue = shutdown_steps.response_queue
        manager.ai_process = shutdown_steps.process
        # is_alive after the join: False if the worker exited on its shutdown message
        shutdown_steps.process.is_alive.side_effect = [not worker_exits, False, False]
        return manager, shutdown_steps

    def test_signal_ending_the_engine_shuts_down_the_ai_workers(self, mocker, caplog):
        """SIGINT/SIGTERM exit through main's shutdown path, which shuts the AI workers down.

        The handler itself does not log: logging while the interrupted code writes to stderr
        raised a reentrant-call RuntimeError that replaced SystemExit. main logs afterwards.
        """
        import signal

        installed_handlers = {}
        mocker.patch.object(
            bitmappy.signal,
            'signal',
            side_effect=lambda signal_number, handler: installed_handlers.update({
                signal_number: handler
            }),
        )
        mocker.patch.object(bitmappy.multiprocessing, 'set_start_method')
        mocker.patch.object(bitmappy, 'load_ai_training_data')
        engine_class = mocker.patch.object(bitmappy, 'GameEngine')

        handlers_while_running: dict[int, object] = {}

        # The signal arrives while the engine runs
        def deliver_signal_while_running():
            handlers_while_running.update(installed_handlers)
            logged_before_handler = len(caplog.records)
            try:
                installed_handlers[signal.SIGTERM](signal.SIGTERM, None)
            finally:
                assert len(caplog.records) == logged_before_handler

        engine_class.return_value.start.side_effect = deliver_signal_while_running
        shut_down_workers = mocker.patch.object(bitmappy, 'shut_down_running_ai_workers')

        # main() sets no logger level: --log-level is the level (BUGS.md #236)
        editor_logger = logging.getLogger('game.tools.bitmappy')
        level_before_main = editor_logger.level
        with caplog.at_level(logging.INFO), pytest.raises(SystemExit) as exit_info:
            bitmappy.main()

        assert editor_logger.level == level_before_main
        assert exit_info.value.code == ExitCode.TERMINATED
        assert f'Received signal {signal.SIGTERM}' in caplog.text
        # The engine's handler (glitchygames/engine/game_engine.py), whose re-entry guard
        # ignores a repeated signal while the run tears down
        assert handlers_while_running == {
            signal.SIGINT: exit_on_signal,
            signal.SIGTERM: exit_on_signal,
        }
        assert installed_handlers[signal.SIGTERM] == signal.SIG_IGN
        shut_down_workers.assert_called_once_with()

    def test_shutdown_sends_the_message_and_joins_without_terminating(self, mocker):
        """A worker that exits on its shutdown message is joined, not terminated."""
        from bitmappy.ai_manager import AI_WORKER_JOIN_TIMEOUT_SECONDS

        manager, shutdown_steps = self._manager_with_worker(mocker, worker_exits=True)

        manager.cleanup()

        assert shutdown_steps.mock_calls[:2] == [
            mocker.call.request_queue.put(None, timeout=1.0),
            mocker.call.process.join(timeout=AI_WORKER_JOIN_TIMEOUT_SECONDS),
        ]
        shutdown_steps.process.terminate.assert_not_called()
        shutdown_steps.process.kill.assert_not_called()
        assert manager.ai_process is None
        assert manager.ai_request_queue is None

    def test_shutdown_terminates_a_worker_that_does_not_exit(self, mocker):
        """A worker still alive after the join timeout is terminated."""
        from bitmappy.ai_manager import AI_WORKER_JOIN_TIMEOUT_SECONDS

        manager, shutdown_steps = self._manager_with_worker(mocker, worker_exits=False)

        manager.cleanup()

        shutdown_steps.request_queue.put.assert_called_once_with(None, timeout=1.0)
        shutdown_steps.process.join.assert_any_call(timeout=AI_WORKER_JOIN_TIMEOUT_SECONDS)
        shutdown_steps.process.terminate.assert_called_once_with()
        shutdown_steps.process.kill.assert_not_called()

    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_shut_down_running_ai_workers_cleans_up_each_started_worker_once(self, mocker):
        """Started managers are shut down by the signal path; a second call does nothing."""
        from bitmappy import ai_manager

        process_class = mocker.patch.object(ai_manager.multiprocessing, 'Process')
        mocker.patch.object(ai_manager.multiprocessing, 'Queue')
        manager = ai_manager.AIManager(editor=mocker.Mock())
        manager.setup()
        cleanup = mocker.spy(manager, 'cleanup')
        process_class.return_value.is_alive.return_value = False

        ai_manager.shut_down_running_ai_workers()
        ai_manager.shut_down_running_ai_workers()

        cleanup.assert_called_once_with()
        process_class.return_value.join.assert_called_once()

    def test_worker_process_ignores_sigint(self, mocker):
        """The worker ignores a terminal's Ctrl-C so the editor can send its shutdown message."""
        import signal

        from bitmappy import ai_worker

        # This process is no worker, and has no parent to end with
        mocker.patch.object(ai_worker, 'end_with_the_parent')
        set_handler = mocker.patch.object(ai_worker.signal, 'signal')
        worker = mocker.patch.object(ai_worker, 'run_ai_worker')
        request_queue = mocker.Mock()
        response_queue = mocker.Mock()
        log_connection = mocker.Mock()
        log_level = logging.INFO
        send_logs = mocker.patch.object(ai_worker, 'send_logs_to_parent')

        ai_worker.run_ai_worker_process(request_queue, response_queue, log_connection, log_level)

        set_handler.assert_called_once_with(signal.SIGINT, signal.SIG_IGN)
        worker.assert_called_once_with(request_queue, response_queue)
        send_logs.assert_called_once_with(log_connection, level=log_level)

    def test_worker_process_watches_the_editor_before_anything_else(self, mocker):
        """An editor killed while its worker still starts must not leave it either."""
        from bitmappy import ai_worker

        calls = mocker.Mock()
        mocker.patch.object(ai_worker, 'end_with_the_parent', calls.end_with_the_parent)
        mocker.patch.object(ai_worker.signal, 'signal', calls.set_handler)
        mocker.patch.object(ai_worker, 'run_ai_worker', calls.run_ai_worker)
        mocker.patch.object(ai_worker, 'send_logs_to_parent')

        ai_worker.run_ai_worker_process(mocker.Mock(), mocker.Mock(), mocker.Mock(), logging.INFO)

        assert [call[0] for call in calls.mock_calls] == [
            'end_with_the_parent',
            'set_handler',
            'run_ai_worker',
        ]


# ---------------------------------------------------------------------------
# TestAiRequestIds
# ---------------------------------------------------------------------------


class TestAiRequestIds:
    """Each AI request gets its own id, even when the wall clock has not moved."""

    def test_two_requests_in_one_frame_get_different_ids(self, mocker):
        """In a replay the wall clock stands still within a frame; the ids still differ."""
        from bitmappy import ai_manager

        mocker.patch('glitchygames.clock.wall_clock_epoch_seconds', return_value=1_700_000_000.0)
        manager = ai_manager.AIManager(editor=mocker.Mock())
        manager.ai_request_queue = mocker.Mock()

        for prompt in ('a red slime', 'a blue slime'):
            manager._submit_ai_request(
                text=prompt,
                messages=[{'role': 'user', 'content': prompt}],
                relevant_examples=[],
                conversation_history=None,
                last_sprite_content=None,
            )

        request_ids = [
            put_call.args[0].request_id for put_call in manager.ai_request_queue.put.call_args_list
        ]
        assert len(request_ids) == 2
        assert request_ids[0] != request_ids[1]
        assert set(manager.pending_ai_requests) == set(request_ids)


# ---------------------------------------------------------------------------
# TestScrollArrowSprite
# ---------------------------------------------------------------------------


class TestScrollArrowSprite:
    """Tests for ScrollArrowSprite class."""

    def test_up_arrow_creation(self, mock_groups):
        """Up arrow sprite initializes correctly."""
        arrow = ScrollArrowSprite(
            x=10,
            y=20,
            width=20,
            height=20,
            groups=mock_groups,
            direction='up',
        )
        assert arrow.direction == 'up'
        assert arrow.name == 'Scroll up Arrow'
        assert arrow.visible is False

    def test_down_arrow_creation(self, mock_groups):
        """Down arrow sprite initializes correctly."""
        arrow = ScrollArrowSprite(
            x=10,
            y=20,
            width=20,
            height=20,
            groups=mock_groups,
            direction='down',
        )
        assert arrow.direction == 'down'
        assert arrow.name == 'Scroll down Arrow'

    def test_plus_arrow_creation(self, mock_groups):
        """Plus arrow sprite initializes correctly."""
        arrow = ScrollArrowSprite(
            x=0,
            y=0,
            width=20,
            height=20,
            groups=mock_groups,
            direction='plus',
        )
        assert arrow.direction == 'plus'

    def test_set_direction_changes(self, mock_groups):
        """set_direction changes direction and redraws."""
        arrow = ScrollArrowSprite(x=0, y=0, width=20, height=20, groups=mock_groups, direction='up')
        arrow.set_direction('down')
        assert arrow.direction == 'down'
        assert arrow.dirty == 1

    def test_set_direction_same_no_change(self, mock_groups):
        """set_direction with same direction does nothing."""
        arrow = ScrollArrowSprite(x=0, y=0, width=20, height=20, groups=mock_groups, direction='up')
        arrow.dirty = 0
        arrow.set_direction('up')
        # Direction unchanged, dirty should not be set
        assert arrow.dirty == 0

    def test_default_dimensions(self, mock_groups):
        """Default dimensions are 20x20."""
        arrow = ScrollArrowSprite(groups=mock_groups)
        assert arrow.rect is not None
        assert arrow.rect.width == 20
        assert arrow.rect.height == 20


# ---------------------------------------------------------------------------
# TestFilmStripSpriteGetFramePixelData
# ---------------------------------------------------------------------------


def _real_film_strip_sprite(editor, tmp_path, frame_counts):
    """Open a sprite in the real editor and return the first animation's real film strip sprite.

    Returns:
        FilmStripSprite: The strip's sprite, its widget and the editor connected as in the app.

    """
    open_sprite(editor=editor, directory=tmp_path, frame_counts=frame_counts)
    return editor.film_strip_sprites[next(iter(frame_counts))]


def _strip_frames(strip_sprite):
    """Return the frames of the animation a film strip shows (its widget's own sprite).

    Returns:
        list[SpriteFrame]: The frames, as a live list.

    """
    widget = strip_sprite.film_strip_widget
    return next(iter(widget.animated_sprite.animation_data.values()))


class TestFilmStripSpriteGetFramePixelData:
    """Tests for FilmStripSprite._get_frame_pixel_data method."""

    def _make_film_strip_sprite(self, mock_groups, mocker, animated_sprite=None):
        """Create a FilmStripSprite with mocked dependencies."""
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        widget.animated_sprite = animated_sprite
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_no_animated_sprite(self, mock_groups, mocker):
        """Returns None when no animated sprite is available."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker, animated_sprite=None)
        result = sprite._get_frame_pixel_data('idle', 0)
        assert result is None

    def test_frame_index_out_of_range(self, bitmap_editor, tmp_path):
        """Returns None when frame index is out of range."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        result = sprite._get_frame_pixel_data('idle', 5)
        assert result is None

    def test_animation_not_found(self, bitmap_editor, tmp_path):
        """Returns None when animation name is not found."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})
        # The idle strip shows idle only: walk is another strip's
        result = sprite._get_frame_pixel_data('walk', 0)
        assert result is None

    def test_frame_with_get_pixel_data(self, bitmap_editor, tmp_path):
        """Returns pixel data from frame.get_pixel_data(), with the frame itself."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        frame = _strip_frames(sprite)[0]
        pixel_data = [(index * 10, 255 - index * 10, 0, 255) for index in range(16)]
        frame.set_pixel_data(pixel_data)
        result = sprite._get_frame_pixel_data('idle', 0)
        assert result is not None
        assert result[0] is frame
        assert result[1] == pixel_data

    def test_frame_with_no_pixel_list_reads_its_surface(self, bitmap_editor, tmp_path):
        """A real frame given no pixel list supplies its surface's pixels."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        _strip_frames(sprite)[0] = make_frame_without_a_pixel_list(
            width=2, height=1, color=(255, 0, 0, 255)
        )
        result = sprite._get_frame_pixel_data('idle', 0)
        assert result is not None
        assert [tuple(pixel)[:3] for pixel in result[1]] == [(255, 0, 0), (255, 0, 0)]

    def test_frame_of_no_pixels(self, bitmap_editor, tmp_path):
        """A real frame with a zero-size surface has no pixel data."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        _strip_frames(sprite)[0] = SpriteFrame(pygame.Surface((0, 0), pygame.SRCALPHA))
        result = sprite._get_frame_pixel_data('idle', 0)
        assert result is None

    def test_frame_with_empty_pixel_data(self, bitmap_editor, tmp_path):
        """Returns None when pixel data is empty (a real frame one pixel wide and none tall)."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        frame = SpriteFrame(pygame.Surface((1, 0), pygame.SRCALPHA))
        assert frame.get_pixel_data() == []
        _strip_frames(sprite)[0] = frame
        result = sprite._get_frame_pixel_data('idle', 0)
        assert result is None


# ---------------------------------------------------------------------------
# TestFilmStripSpriteGetFrameDimensions
# ---------------------------------------------------------------------------


class TestFilmStripSpriteGetFrameDimensions:
    """Tests for FilmStripSprite._get_frame_dimensions method."""

    def _make_film_strip_sprite(self, mock_groups, mocker):
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        widget.parent_canvas = None
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_frame_with_image(self, mock_groups, mocker):
        """Returns dimensions from frame.image.get_size()."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        frame = mocker.MagicMock()
        frame.image.get_size.return_value = (16, 16)
        assert sprite._get_frame_dimensions(frame) == (16, 16)

    def test_frame_size_comes_from_its_image_not_the_canvas(self, mock_groups, mocker):
        """A real frame's own image decides its size, whatever the canvas's."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite.film_strip_widget.parent_canvas = mocker.MagicMock()
        sprite.film_strip_widget.parent_canvas.pixels_across = 64
        sprite.film_strip_widget.parent_canvas.pixels_tall = 48
        frame = SpriteFrame(pygame.Surface((16, 8), pygame.SRCALPHA))
        assert sprite._get_frame_dimensions(frame) == (16, 8)

    def test_one_pixel_frame_without_a_canvas(self, mock_groups, mocker):
        """With no canvas a real one-pixel frame is still one pixel, never a 32x32 default."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite.film_strip_widget.parent_canvas = None
        frame = SpriteFrame(pygame.Surface((1, 1), pygame.SRCALPHA))
        assert sprite._get_frame_dimensions(frame) == (1, 1)


# ---------------------------------------------------------------------------
# TestFilmStripSpriteFindFrameLayout
# ---------------------------------------------------------------------------


class TestFilmStripSpriteFindFrameLayout:
    """Tests for FilmStripSprite._find_frame_layout method."""

    def _make_film_strip_sprite(self, mock_groups, mocker):
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_frame_found(self, mock_groups, mocker):
        """Returns frame layout when found."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        mock_rect = pygame.Rect(10, 10, 40, 40)
        sprite.film_strip_widget.frame_layouts = {('idle', 0): mock_rect}
        result = sprite._find_frame_layout('idle', 0)
        assert result == mock_rect

    def test_frame_not_found(self, mock_groups, mocker):
        """Returns None when frame layout is not found."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite.film_strip_widget.frame_layouts = {}
        result = sprite._find_frame_layout('idle', 0)
        assert result is None


# ---------------------------------------------------------------------------
# TestFilmStripSpriteScreenToPixelCoords
# ---------------------------------------------------------------------------


class TestFilmStripSpriteScreenToPixelCoords:
    """Tests for FilmStripSprite._screen_to_pixel_coords method."""

    def _make_film_strip_sprite(self, mock_groups, mocker):
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_coords_inside_frame(self, mock_groups, mocker):
        """Returns pixel coordinates when click is inside frame."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        frame_layout = pygame.Rect(10, 10, 40, 40)
        # Click at center of frame
        result = sprite._screen_to_pixel_coords(30, 30, frame_layout, 16, 16)
        assert result is not None
        pixel_x, pixel_y = result
        assert 0 <= pixel_x < 16
        assert 0 <= pixel_y < 16

    def test_coords_outside_frame(self, mock_groups, mocker):
        """Returns None when click is outside frame."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        frame_layout = pygame.Rect(10, 10, 40, 40)
        result = sprite._screen_to_pixel_coords(100, 100, frame_layout, 16, 16)
        assert result is None

    def test_coords_at_frame_edge(self, mock_groups, mocker):
        """Coords at frame edge are clamped to valid range."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        frame_layout = pygame.Rect(0, 0, 40, 40)
        result = sprite._screen_to_pixel_coords(0, 0, frame_layout, 16, 16)
        assert result is not None
        pixel_x, pixel_y = result
        assert pixel_x >= 0
        assert pixel_y >= 0


# ---------------------------------------------------------------------------
# TestFilmStripSpriteUpdateColorSliders
# ---------------------------------------------------------------------------


class TestFilmStripSpriteUpdateColorSliders:
    """Tests for FilmStripSprite._update_color_sliders method."""

    def _make_film_strip_sprite(self, mock_groups, mocker):
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_no_parent_scene(self, mock_groups, mocker):
        """Does nothing when no parent_scene."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite.parent_scene = None
        # Should not raise
        sprite._update_color_sliders(255, 128, 0, 200)

    def test_with_parent_scene(self, mock_groups, mocker):
        """Sets the scene's color once, with all four RGBA channels."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        mock_scene = mocker.MagicMock()
        sprite.parent_scene = mock_scene
        sprite._update_color_sliders(100, 150, 200, 250)
        mock_scene.apply_color.assert_called_once_with(red=100, green=150, blue=200, alpha=250)


# ---------------------------------------------------------------------------
# TestFilmStripSpriteSampleColorFromFrame
# ---------------------------------------------------------------------------


class TestFilmStripSpriteSampleColorFromFrame:
    """Tests for FilmStripSprite._sample_color_from_frame method."""

    def _make_film_strip_sprite(self, mock_groups, mocker):
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        widget.animated_sprite = None
        widget.frame_layouts = {}
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_no_pixel_data_returns_early(self, mock_groups, mocker):
        """Returns early when no pixel data available."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        # No animated sprite, so _get_frame_pixel_data returns None
        sprite._sample_color_from_frame('idle', 0, 20, 20)
        # Should not raise

    def test_no_frame_layout_returns_early(self, bitmap_editor, tmp_path):
        """Returns early when frame layout not found: the editor's color is unchanged."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        _strip_frames(sprite)[0].set_pixel_data([(255, 0, 0, 255)] * 16)
        color_before = bitmap_editor.color_well.active_color
        # The strip has not laid the frame out (as before its first layout)
        sprite.film_strip_widget.frame_layouts.clear()
        sprite._sample_color_from_frame('idle', 0, 20, 20)
        assert bitmap_editor.color_well.active_color == color_before

    def test_successful_color_sampling_rgba(self, bitmap_editor, tmp_path):
        """Successfully samples an RGBA color: the editor's color takes it, alpha included."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        _strip_frames(sprite)[0].set_pixel_data([(255, 0, 0, 128)] * 16)
        frame_layout = sprite.film_strip_widget.frame_layouts['idle', 0]
        sprite._sample_color_from_frame('idle', 0, *frame_layout.center)
        assert bitmap_editor.color_well.active_color == (255, 0, 0, 128)
        assert bitmap_editor.alpha_slider.value == 128

    def test_successful_color_sampling_rgb(self, bitmap_editor, tmp_path):
        """Successfully samples an RGB color (no alpha): it is taken as opaque."""
        sprite = _real_film_strip_sprite(bitmap_editor, tmp_path, {'idle': 1})
        _strip_frames(sprite)[0].set_pixel_data([(0, 255, 0)] * 16)
        frame_layout = sprite.film_strip_widget.frame_layouts['idle', 0]
        sprite._sample_color_from_frame('idle', 0, *frame_layout.center)
        assert bitmap_editor.color_well.active_color == (0, 255, 0, 255)


# ---------------------------------------------------------------------------
# TestFilmStripSpriteHoverEffects
# ---------------------------------------------------------------------------


class TestFilmStripSpriteHoverEffects:
    """Tests for FilmStripSprite hover effect methods."""

    def _make_film_strip_sprite(self, mock_groups, mocker):
        from bitmappy.film_strip_sprite import FilmStripSprite

        widget = mocker.MagicMock()
        return FilmStripSprite(
            film_strip_widget=widget,
            x=0,
            y=0,
            width=200,
            height=50,
            groups=mock_groups,
        )

    def test_show_frame_hover_effect(self, mock_groups, mocker):
        """Sets hovered_frame and marks dirty."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite._show_frame_hover_effect(('idle', 0))
        assert sprite.film_strip_widget.hovered_frame == ('idle', 0)
        assert sprite.dirty == 1

    def test_show_preview_hover_effect(self, mock_groups, mocker):
        """Sets hovered_preview and marks dirty."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite._show_preview_hover_effect('idle')
        assert sprite.film_strip_widget.hovered_preview == 'idle'
        assert sprite.dirty == 1

    def test_show_strip_hover_effect(self, mock_groups, mocker):
        """Sets strip hover state and marks dirty."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite._show_strip_hover_effect()
        assert sprite.film_strip_widget.hovered_frame is None
        assert sprite.film_strip_widget.is_hovering_strip is True
        assert sprite.dirty == 1

    def test_clear_hover_effects(self, mock_groups, mocker):
        """Clears all hover state and marks dirty."""
        sprite = self._make_film_strip_sprite(mock_groups, mocker)
        sprite._clear_hover_effects()
        assert sprite.film_strip_widget.hovered_frame is None
        assert sprite.film_strip_widget.hovered_preview is None
        assert sprite.film_strip_widget.is_hovering_strip is False
        assert sprite.film_strip_widget.hovered_removal_button is None
        assert sprite.dirty == 1


# ---------------------------------------------------------------------------
# TestFilmStripSpriteOnMouseMotionEvent
# ---------------------------------------------------------------------------


class TestFilmStripSpriteOnMouseMotionEvent:
    """FilmStripSprite's hover, from mouse motion the running editor's frames deliver.

    The real editor, each motion posted as a player's input (``post_input_event``) and delivered
    by the engine's own frame (``process_events``), on the editor's one film strip at start.
    """

    @pytest.mark.draws_frames
    def test_motion_over_frame(self):
        """Mouse over a frame sets frame hover, and the strip is drawn again."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.move_mouse(editor.empty_place())
            editor.settle()
            animation = editor.scene.selected_animation
            strip_before = editor.strip_screen_digest(animation)

            editor.move_mouse(editor.frame_position(animation=animation, frame=0))
            editor.settle()

            assert editor.strip_sprite(animation).film_strip_widget.hovered_frame == (animation, 0)
            assert editor.strip_screen_digest(animation) != strip_before

    @pytest.mark.draws_frames
    def test_motion_over_preview(self):
        """Mouse over preview area sets preview hover."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            animation = editor.scene.selected_animation

            editor.move_mouse(editor.preview_position(animation))

            assert editor.strip_sprite(animation).film_strip_widget.hovered_preview == animation

    @pytest.mark.draws_frames
    def test_motion_over_strip_area(self):
        """Mouse over strip area (not frame/preview) sets strip hover."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            animation = editor.scene.selected_animation

            editor.move_mouse(editor.strip_position_off_frames_and_previews(animation))

            assert editor.strip_sprite(animation).film_strip_widget.is_hovering_strip is True

    @pytest.mark.draws_frames
    def test_motion_outside_strip(self):
        """Mouse outside film strip clears hover effects."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            animation = editor.scene.selected_animation
            widget = editor.strip_sprite(animation).film_strip_widget
            editor.move_mouse(editor.frame_position(animation=animation, frame=0))
            assert widget.hovered_frame == (animation, 0)

            editor.move_mouse(editor.canvas_point(x=4, y=4))

            assert widget.hovered_frame is None
            assert widget.hovered_preview is None
            assert widget.is_hovering_strip is False

    @pytest.mark.draws_frames
    def test_motion_clears_preview_hover_when_leaving_preview(self):
        """Leaving preview area clears preview hover."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            animation = editor.scene.selected_animation
            widget = editor.strip_sprite(animation).film_strip_widget
            editor.move_mouse(editor.preview_position(animation))
            assert widget.hovered_preview == animation

            editor.move_mouse(editor.strip_position_off_frames_and_previews(animation))

            assert widget.hovered_preview is None


# ---------------------------------------------------------------------------
# TestAnimatedCanvasSpriteDragMethods
# ---------------------------------------------------------------------------


class TestAnimatedCanvasSpriteDragMethods:
    """Tests for AnimatedCanvasSprite drag-related methods."""

    def _make_canvas_sprite(self, mock_groups, mocker):
        """Create an AnimatedCanvasSprite with mocked dependencies."""
        from bitmappy.animated_canvas import AnimatedCanvasSprite

        animated_sprite = mocker.MagicMock()
        animated_sprite.current_animation = 'idle'
        animated_sprite.current_frame = 0
        animated_sprite.animation_data = {
            'idle': [mocker.MagicMock()],
        }
        animated_sprite.frames = {'idle': [mocker.MagicMock()]}
        animated_sprite.is_playing = False
        animated_sprite.is_static_sprite.return_value = False

        frame = animated_sprite.animation_data['idle'][0]
        frame.get_pixel_data.return_value = [(255, 0, 0, 255)] * (32 * 32)
        frame.pixels = [(255, 0, 0, 255)] * (32 * 32)
        frame._image = pygame.Surface((32, 32))

        return AnimatedCanvasSprite(
            animated_sprite=animated_sprite,
            name='test_canvas',
            x=0,
            y=0,
            pixels_across=32,
            pixels_tall=32,
            pixel_width=10,
            pixel_height=10,
            groups=mock_groups,
        )

    def test_cache_drag_frame_first_time(self, mock_groups, mocker):
        """Caching drag frame stores frame reference."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        assert canvas._drag_frame is None
        canvas._cache_drag_frame()
        assert canvas._drag_frame is canvas.animated_sprite.animation_data['idle'][0]

    def test_cache_drag_frame_already_cached(self, mock_groups, mocker):
        """Second cache call does not overwrite existing cached frame."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        sentinel = object()
        canvas._drag_frame = sentinel
        canvas._cache_drag_frame()
        assert canvas._drag_frame is sentinel

    def test_get_old_pixel_color_no_drag_frame(self, mock_groups, mocker):
        """Without drag frame, returns canvas pixel color."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas._drag_frame = None
        canvas.pixels[0] = (100, 200, 50, 255)
        result = canvas._get_old_pixel_color(0)
        assert result == (100, 200, 50, 255)

    def test_get_old_pixel_color_from_drag_frame_pixels(self, mock_groups, mocker):
        """With drag frame.pixels, returns frame pixel color."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = mocker.MagicMock()
        frame.pixels = [(10, 20, 30, 255)] * (32 * 32)
        canvas._drag_frame = frame
        result = canvas._get_old_pixel_color(0)
        assert result == (10, 20, 30, 255)

    def test_get_old_pixel_color_fallback_get_pixel_data(self, mock_groups, mocker):
        """A frame with no pixel list (built from a surface) gives its image's pixel."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas._drag_frame = make_frame_without_a_pixel_list(
            width=32, height=32, color=(50, 60, 70, 255)
        )
        result = canvas._get_old_pixel_color(0)
        assert result == (50, 60, 70, 255)

    def test_update_drag_frame_pixel_no_drag_frame(self, mock_groups, mocker):
        """Does nothing when drag frame is None."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas._drag_frame = None
        canvas._update_drag_frame_pixel(0, (255, 0, 0, 255))
        # Should not raise

    def test_update_drag_frame_pixel_fast_path(self, mock_groups, mocker):
        """Updates pixel directly in frame.pixels."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = mocker.MagicMock()
        frame.pixels = [(0, 0, 0, 255)] * (32 * 32)
        canvas._drag_frame = frame
        canvas._update_drag_frame_pixel(5, (255, 0, 0, 255))
        assert frame.pixels[5] == (255, 0, 0, 255)

    def test_update_drag_frame_pixel_slow_path(self, mock_groups, mocker):
        """A frame with no pixel list is written through set_pixel_data, which gives it one."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = make_frame_without_a_pixel_list(width=32, height=32, color=(0, 0, 0, 255))
        canvas._drag_frame = frame
        canvas._update_drag_frame_pixel(5, (255, 0, 0, 255))
        assert frame.pixels[5] == (255, 0, 0, 255)
        assert frame.image.get_at((5, 0)) == (255, 0, 0, 255)

    def test_the_slow_path_forgets_the_drag_frames_surfaces(self, mock_groups, mocker):
        """A pixel written through set_pixel_data drops that frame's cached surfaces."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = make_frame_without_a_pixel_list(width=32, height=32, color=(0, 0, 0, 255))
        canvas._drag_frame = frame

        canvas._update_drag_frame_pixel(5, (255, 0, 0, 255))

        canvas.animated_sprite.forget_frame_surfaces.assert_called_once_with(frame)

    def test_the_fast_path_leaves_the_cache_to_the_flush(self, mock_groups, mocker):
        """A pixel written into frame.pixels forgets nothing yet: the drag's flush does."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = mocker.MagicMock()
        frame.pixels = [(0, 0, 0, 255)] * (32 * 32)
        canvas._drag_frame = frame

        canvas._update_drag_frame_pixel(5, (255, 0, 0, 255))

        canvas.animated_sprite.forget_frame_surfaces.assert_not_called()

    def test_rebuild_frame_image_from_pixels(self, mock_groups, mocker):
        """Rebuilds frame image from pixel data."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = SpriteFrame(pygame.Surface((4, 4), pygame.SRCALPHA))
        # One pixel more than the 4x4 image holds: it must not be drawn anywhere
        frame.pixels = [(255, 0, 0, 255)] * 15 + [(0, 0, 255, 128), (0, 255, 0, 255)]
        canvas._rebuild_frame_image_from_pixels(frame)
        # The frame's image now shows its pixels, in row-major order
        assert tuple(frame.image.get_at((0, 0))) == (255, 0, 0, 255)
        assert tuple(frame.image.get_at((2, 3))) == (255, 0, 0, 255)
        assert tuple(frame.image.get_at((3, 3))) == (0, 0, 255, 128)
        rgb_rows = pygame.surfarray.array3d(frame.image).reshape(-1, 3)
        assert (0, 255, 0) not in {tuple(int(component) for component in row) for row in rgb_rows}

    def test_rebuild_frame_image_draws_the_frames_pixels(self, mock_groups, mocker):
        """The frame's image is rebuilt from its pixel list."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = make_frame_without_a_pixel_list(width=4, height=4, color=(0, 0, 0, 255))
        frame.pixels = [(255, 0, 0, 255)] * 16
        canvas._rebuild_frame_image_from_pixels(frame)
        assert frame.image.get_at((3, 3)) == (255, 0, 0, 255)
        # Should not raise

    def test_rebuild_frame_image_draws_the_frame_pixels(self, mock_groups, mocker):
        """The rebuilt image draws the pixels written into the frame's pixel list."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = SpriteFrame(pygame.Surface((4, 4)))
        frame.pixels = [(255, 0, 0, 255)] * 16
        canvas._rebuild_frame_image_from_pixels(frame)
        assert tuple(frame.image.get_at((3, 3)))[:3] == (255, 0, 0)

    def test_flush_batched_drag_pixels(self, mock_groups, mocker):
        """Flushes drag pixel changes to frame."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas._drag_pixels = {
            (0, 0): (0, 0, (0, 0, 0, 255), (255, 0, 0, 255)),
            (1, 0): (1, 0, (0, 0, 0, 255), (0, 255, 0, 255)),
        }
        frame = canvas.animated_sprite.animation_data['idle'][0]
        frame.get_pixel_data.return_value = [(0, 0, 0, 255)] * (32 * 32)
        canvas._flush_batched_drag_pixels()
        frame.set_pixel_data.assert_called_once()

    def test_flush_batched_drag_pixels_on_an_animation_the_sprite_lacks(self, mock_groups, mocker):
        """Does nothing when the canvas is on an animation its sprite does not have."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas.current_animation = 'walk'
        canvas._drag_pixels = {(0, 0): (0, 0, (0, 0, 0), (255, 0, 0))}
        canvas._flush_batched_drag_pixels()
        canvas.animated_sprite.forget_frame_surfaces.assert_not_called()
        # Should not raise

    def test_sync_drag_frame_surface(self, mock_groups, mocker):
        """Syncs drag frame surface from pixels."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = mocker.MagicMock()
        frame.pixels = [(255, 0, 0, 255)] * 16
        canvas._drag_frame = frame
        canvas._sync_drag_frame_surface()
        frame.set_pixel_data.assert_called_once()

    def test_sync_drag_frame_surface_no_drag_frame(self, mock_groups, mocker):
        """Does nothing when no drag frame."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        assert canvas._drag_frame is None
        canvas._sync_drag_frame_surface()
        assert canvas._drag_frame is None
        # Should not raise

    def test_sync_drag_frame_surface_error_handled(self, mock_groups, mocker):
        """Handles error during frame sync gracefully."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = mocker.MagicMock()
        frame.pixels = [(255, 0, 0, 255)]
        frame.set_pixel_data.side_effect = TypeError('test')
        canvas._drag_frame = frame
        canvas._sync_drag_frame_surface()
        # Should not raise

    def test_submit_drag_pixel_changes_to_undo(self, mock_groups, mocker):
        """Submits pixel changes to undo system."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        mock_scene = mocker.MagicMock()
        mock_scene.applying_undo_redo = False
        mock_scene.current_pixel_changes_dict = {}
        canvas.parent_scene = mock_scene
        canvas._drag_pixels = {
            (0, 0): (0, 0, (0, 0, 0, 255), (255, 0, 0, 255)),
        }
        canvas._submit_drag_pixel_changes_to_undo()
        # Merged into the dict the scene submits from (BUGS.md #101)
        assert mock_scene.current_pixel_changes_dict == {
            (0, 0): (0, 0, (0, 0, 0, 255), (255, 0, 0, 255)),
        }
        mock_scene.submit_pixel_changes_if_ready.assert_called_once_with()

    def test_submit_drag_pixel_changes_no_parent_scene(self, mock_groups, mocker):
        """Does nothing when no parent scene."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas.parent_scene = None
        canvas._drag_pixels = {(0, 0): (0, 0, (0, 0, 0), (255, 0, 0))}
        canvas._submit_drag_pixel_changes_to_undo()
        # Should not raise


# ---------------------------------------------------------------------------
# TestAnimatedCanvasSpriteDragCleanup
# ---------------------------------------------------------------------------


class TestAnimatedCanvasSpriteDragCleanup:
    """Tests for AnimatedCanvasSprite drag cleanup and empty-change handling."""

    def _make_canvas_sprite(self, mock_groups, mocker):
        """Create an AnimatedCanvasSprite with mocked dependencies."""
        from bitmappy.animated_canvas import AnimatedCanvasSprite

        animated_sprite = mocker.MagicMock()
        animated_sprite.current_animation = 'idle'
        animated_sprite.current_frame = 0
        animated_sprite.animation_data = {
            'idle': [mocker.MagicMock()],
        }
        animated_sprite.frames = {'idle': [mocker.MagicMock()]}
        animated_sprite.is_playing = False
        animated_sprite.is_static_sprite.return_value = False

        frame = animated_sprite.animation_data['idle'][0]
        frame.get_pixel_data.return_value = [(255, 0, 0, 255)] * (32 * 32)
        frame.pixels = [(255, 0, 0, 255)] * (32 * 32)
        frame._image = pygame.Surface((32, 32))

        return AnimatedCanvasSprite(
            animated_sprite=animated_sprite,
            name='test_canvas',
            x=0,
            y=0,
            pixels_across=32,
            pixels_tall=32,
            pixel_width=10,
            pixel_height=10,
            groups=mock_groups,
        )

    def test_submit_drag_pixel_changes_applying_undo(self, mock_groups, mocker):
        """Does nothing during undo/redo application."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        mock_scene = mocker.MagicMock()
        mock_scene.applying_undo_redo = True
        canvas.parent_scene = mock_scene
        canvas._drag_pixels = {(0, 0): (0, 0, (0, 0, 0), (255, 0, 0))}
        canvas._submit_drag_pixel_changes_to_undo()
        # Should not modify scene

    def test_submit_drag_pixel_changes_empty(self, mock_groups, mocker):
        """Does nothing when no pixel changes."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        mock_scene = mocker.MagicMock()
        mock_scene.applying_undo_redo = False
        canvas.parent_scene = mock_scene
        canvas._drag_pixels = {}
        canvas._submit_drag_pixel_changes_to_undo()
        # Should not raise

    def test_cleanup_drag_state(self, mock_groups, mocker):
        """Cleans up all drag-related state."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        frame = SpriteFrame(pygame.Surface((4, 4)))
        canvas._drag_frame = frame
        canvas._drag_active = True
        canvas._drag_pixels = {(0, 0): (0, 0, (0, 0, 0), (255, 0, 0))}
        canvas._drag_frame_painted = True
        canvas._cleanup_drag_state()
        assert canvas._drag_active is False
        assert canvas._drag_pixels == {}
        assert canvas._drag_frame_painted is False
        assert canvas._drag_frame is None

    def test_cleanup_drag_state_no_drag_frame(self, mock_groups, mocker):
        """Cleanup works even without a drag frame."""
        canvas = self._make_canvas_sprite(mock_groups, mocker)
        canvas._drag_active = True
        canvas._drag_pixels = {}
        if hasattr(canvas, '_drag_frame'):
            del canvas._drag_frame
        canvas._cleanup_drag_state()
        assert canvas._drag_active is False
