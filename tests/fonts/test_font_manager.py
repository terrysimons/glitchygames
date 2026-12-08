"""Tests for glitchygames/fonts/font_manager.py.

Every test loads real fonts and renders onto real surfaces. The engine's default font is the
bundled Bitstream Vera, loaded from its file; only a font a game names goes through pygame's
system font lookup (SysFont). Tests that need a system font register one in pygame's own font
table (the fake_system_fonts fixture), so they never depend on the fonts this machine has.
"""

import argparse
import contextlib
import logging
import shutil
import sys
import types
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pygame
import pygame.font
import pygame.freetype
import pygame.sysfont
import pytest

from glitchygames.checks import required
from glitchygames.debug.overlay import load_debug_font
from glitchygames.display_mode import set_display_mode
from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.fonts import FontManager, GameFont
from glitchygames.fonts import font_manager as font_manager_module
from glitchygames.fonts import resolver as resolver_module
from glitchygames.fonts.capabilities import front_end_capabilities
from glitchygames.fonts.catalog import (
    ENGINE_CATALOG_PATH,
    FontCatalog,
    FontsourceSource,
    load_catalog,
)
from glitchygames.fonts.font_cache import FONT_CACHE_ROOT_VARIABLE
from glitchygames.fonts.font_manager import (
    BASE_FONT_DPI,
    BUNDLED_FONT_DIRECTORY,
    DEFAULT_FONT_NAME,
    INK_MEASURED_TEXT,
    SMALLEST_FONT_SIZE,
    TextFont,
    bundled_font,
    bundled_font_path,
    current_game_package,
    face_grid,
    fitted_font,
    font_cache_key,
    font_file_of,
    font_point_size_of,
    ink_extent,
    level_on_line_box,
    line_height,
    pad_to_line_height,
    render_label,
    render_line,
    screen_font,
)
from glitchygames.fonts.resolver import missing_fonts, resolve_font_file
from glitchygames.fonts.scripts import SCRIPT_RANGES
from glitchygames.fonts.shaping import render_shaped_line
from glitchygames.scenes.builtin_scenes.game_over_scene import CenteredLineSprite
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.scenes.scene import Scene, SceneManager
from glitchygames.ui import InputBox
from glitchygames.ui.message_screen import MessageScreen
from tests.fonts.font_fixtures import (
    fixture_catalog,
    fixture_font_path,
    font_manager_pygame_font,
    ink_pixels,
    patch_shaping_capabilities,
    surface_pixels,
)
from tests.fonts.test_font_resolver import GAME_CATALOG_TEXT

if TYPE_CHECKING:
    from collections.abc import Generator

    from glitchygames.engine import GameEngine

# A system font name no machine has: the fake_system_fonts fixture registers it in pygame's
# system font table, pointing at the bundled bold Vera so the tests can tell it apart from the
# default (regular) Vera.
FAKE_SYSTEM_FONT_NAME = 'glitchytestsystemfont'
FAKE_SYSTEM_FONT_FILE = BUNDLED_FONT_DIRECTORY / 'VeraBd.ttf'
DEFAULT_FONT_FILE = BUNDLED_FONT_DIRECTORY / 'Vera.ttf'
SAMPLE_TEXT = 'Glitchy Games 123'


def cache_key(*, font_name: str, font_size: int) -> str:
    """Return the cache key of a font with the default style.

    Args:
        font_name: The font's name.
        font_size: The font's size.

    Returns:
        The key (with the resolved file's path when the name is a catalog font), without the
        font system's prefix.

    """
    settings = FontManager.font_settings({'font_name': font_name, 'font_size': font_size})
    return font_cache_key(
        prefix='', settings=settings, font_path=bundled_font_path(font_name=font_name)
    )


@pytest.fixture(autouse=True)
def font_manager_state():
    """Start and end every test with pygame's font modules up and FontManager's caches empty.

    Yields:
        None: Control to the test.

    """
    pygame.font.init()
    pygame.freetype.init()
    FontManager._font_cache.clear()
    FontManager.OPTIONS.clear()
    yield
    FontManager._font_cache.clear()
    FontManager.OPTIONS.clear()


@pytest.fixture
def fake_system_fonts(mocker):
    """Give pygame a system font table holding only FAKE_SYSTEM_FONT_NAME.

    pygame.sysfont scans the machine's fonts once (initsysfonts) and keeps them in Sysfonts and
    Sysalias. Marking the scan done and replacing both tables makes SysFont find exactly the
    fake font, whatever this machine has installed.

    Args:
        mocker: The pytest-mock fixture.

    """
    mocker.patch.object(pygame.sysfont, 'is_init', new=True)
    mocker.patch.dict(
        pygame.sysfont.Sysfonts,
        {FAKE_SYSTEM_FONT_NAME: {(False, False): str(FAKE_SYSTEM_FONT_FILE)}},
        clear=True,
    )
    mocker.patch.dict(pygame.sysfont.Sysalias, {}, clear=True)


@pytest.fixture
def fontconfig_unavailable(mocker):
    """Make pygame's system font scan fail as it does on a machine without fontconfig.

    pygame warns "'fc-list' is missing, system fonts cannot be loaded on your platform" when
    the scan cannot run (and a similar warning when it times out under load). The scan runs on
    the first SysFont call, so the fixture marks it not yet done, empties the font tables it
    would fill, and replaces it with one that only warns.

    Args:
        mocker: The pytest-mock fixture.

    Returns:
        The replaced scan, to check whether anything asked for system fonts.

    """

    def scan_without_fontconfig() -> None:
        warnings.warn(
            "'fc-list' is missing, system fonts cannot be loaded on your platform",
            stacklevel=2,
        )

    mocker.patch.object(pygame.sysfont, 'is_init', new=False)
    mocker.patch.dict(pygame.sysfont.Sysfonts, {}, clear=True)
    mocker.patch.dict(pygame.sysfont.Sysalias, {}, clear=True)
    return mocker.patch.object(
        pygame.sysfont,
        'initsysfonts',
        side_effect=scan_without_fontconfig,
    )


def rendered_size(*, font_file: Path, size: int, text: str = SAMPLE_TEXT) -> tuple[int, int]:
    """Return the size of text rendered with pygame.font from a font file.

    Args:
        font_file: The font file.
        size: The point size.
        text: The text to measure.

    Returns:
        The rendered text's (width, height).

    """
    return pygame.font.Font(font_file, size).size(text)


class QuietTabParent:
    """A tab control's parent that ignores tab changes (its protocol's one handler)."""

    def on_tab_change_event(self, tab: object) -> None:
        """Ignore the change."""
        del tab


class TestBundledFontPath:
    """bundled_font_path names the bundled Bitstream Vera files."""

    def test_the_default_font_name_is_the_bundled_vera(self):
        assert bundled_font_path(font_name=DEFAULT_FONT_NAME) == DEFAULT_FONT_FILE
        assert DEFAULT_FONT_FILE.is_file()

    @pytest.mark.parametrize(
        ('font_name', 'file_name'),
        [
            ('Vera', 'Vera.ttf'),
            ('VeraBd', 'VeraBd.ttf'),
            ('VeraIt', 'VeraIt.ttf'),
            ('VeraBI', 'VeraBI.ttf'),
            ('vera', 'Vera.ttf'),
            ('VERABD', 'VeraBd.ttf'),
        ],
    )
    def test_each_bundled_variant_is_nameable_in_any_case(self, font_name, file_name):
        font_path = bundled_font_path(font_name=font_name)

        assert font_path == BUNDLED_FONT_DIRECTORY / file_name
        assert font_path is not None
        assert font_path.is_file()

    @pytest.mark.parametrize('font_name', ['arial', 'Times', 'Courier', FAKE_SYSTEM_FONT_NAME])
    def test_other_names_are_not_bundled(self, font_name):
        assert bundled_font_path(font_name=font_name) is None


class TestDefaultFontWithoutFontconfig:
    """The default font loads from its file: no system font scan, so no warning (BUGS.md #156)."""

    @pytest.mark.parametrize('font_system', ['freetype', 'pygame'])
    def test_the_default_font_loads_without_a_system_font_scan(
        self, fontconfig_unavailable, font_system
    ):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            loaded_font = FontManager.get_font(font_system=font_system, font_config={})

        fontconfig_unavailable.assert_not_called()
        if font_system == 'freetype':
            assert isinstance(loaded_font, pygame.freetype.Font)
            assert loaded_font.get_rect(SAMPLE_TEXT).width > 0
        else:
            assert isinstance(loaded_font, pygame.font.Font)
            assert loaded_font.size(SAMPLE_TEXT)[0] > 0

    def test_the_freetype_default_font_is_the_bundled_vera(self, fontconfig_unavailable):
        loaded_font = FontManager.font({})

        assert isinstance(loaded_font, pygame.freetype.Font)
        assert Path(loaded_font.path) == DEFAULT_FONT_FILE
        assert loaded_font.size == 14
        assert (
            FontManager._font_cache[cache_key(font_name=DEFAULT_FONT_NAME, font_size=14)]
            is loaded_font
        )

    def test_the_pygame_default_font_is_the_bundled_vera(self, fontconfig_unavailable):
        loaded_font = FontManager.pygame_font({})

        assert isinstance(loaded_font, pygame.font.Font)
        assert loaded_font.size(SAMPLE_TEXT) == rendered_size(font_file=DEFAULT_FONT_FILE, size=14)
        assert (
            FontManager._font_cache[
                'pygame_' + cache_key(font_name=DEFAULT_FONT_NAME, font_size=14)
            ]
            is loaded_font
        )

    def test_the_engine_options_default_font_is_the_bundled_vera(self, fontconfig_unavailable):
        parser = FontManager.args(argparse.ArgumentParser())
        engine_options = vars(parser.parse_args([]))
        FontManager(game=types.SimpleNamespace(engine_options=engine_options))

        with warnings.catch_warnings():
            warnings.simplefilter('error')
            loaded_font = FontManager.get_font()

        assert FontManager.OPTIONS['font_name'] == DEFAULT_FONT_NAME
        assert isinstance(loaded_font, pygame.freetype.Font)
        assert Path(loaded_font.path) == DEFAULT_FONT_FILE

    def test_a_bundled_variant_by_name_loads_its_file(self, fontconfig_unavailable):
        loaded_font = FontManager.font({'font_name': 'VeraBd', 'font_size': 20})

        fontconfig_unavailable.assert_not_called()
        assert isinstance(loaded_font, pygame.freetype.Font)
        assert Path(loaded_font.path) == BUNDLED_FONT_DIRECTORY / 'VeraBd.ttf'
        assert loaded_font.size == 20


class TestNamedSystemFont:
    """A font a game names that is not bundled still goes through pygame's SysFont."""

    def test_freetype_loads_a_named_system_font_through_sysfont(self, fake_system_fonts, mocker):
        system_font = mocker.spy(pygame.freetype, 'SysFont')

        loaded_font = FontManager.font({'font_name': FAKE_SYSTEM_FONT_NAME, 'font_size': 18})

        system_font.assert_called_once()
        assert system_font.call_args.kwargs['name'] == FAKE_SYSTEM_FONT_NAME
        assert system_font.call_args.kwargs['size'] == 18
        assert isinstance(loaded_font, pygame.freetype.Font)
        assert Path(loaded_font.path) == FAKE_SYSTEM_FONT_FILE

    def test_pygame_loads_a_named_system_font_through_sysfont(self, fake_system_fonts, mocker):
        system_font = mocker.spy(pygame.font, 'SysFont')

        loaded_font = FontManager.pygame_font({'font_name': FAKE_SYSTEM_FONT_NAME, 'font_size': 18})

        system_font.assert_called_once_with(FAKE_SYSTEM_FONT_NAME, 18, bold=False, italic=False)
        assert isinstance(loaded_font, pygame.font.Font)
        assert loaded_font.size(SAMPLE_TEXT) == rendered_size(
            font_file=FAKE_SYSTEM_FONT_FILE, size=18
        )

    def test_a_named_system_font_without_fontconfig_warns(self, fontconfig_unavailable):
        """Naming a system font still asks the system: pygame's warnings are not hidden.

        Without fontconfig pygame warns that it cannot scan, then that the named font is missing.
        """
        with warnings.catch_warnings(record=True) as caught_warnings:
            warnings.simplefilter('always')
            FontManager.pygame_font({'font_name': 'arial', 'font_size': 14})

        fontconfig_unavailable.assert_called_once()
        messages = [str(caught_warning.message) for caught_warning in caught_warnings]
        assert any('system fonts cannot be loaded' in message for message in messages)
        assert any("The system font 'arial' couldn't be found" in message for message in messages)

    def test_pygame_font_without_a_size_uses_14(self, fake_system_fonts, mocker):
        """A configuration naming only the font gets the default size."""
        system_font = mocker.spy(pygame.font, 'SysFont')

        loaded_font = FontManager.pygame_font({'font_name': FAKE_SYSTEM_FONT_NAME})

        system_font.assert_called_once_with(FAKE_SYSTEM_FONT_NAME, 14, bold=False, italic=False)
        assert (
            FontManager._font_cache[
                'pygame_' + cache_key(font_name=FAKE_SYSTEM_FONT_NAME, font_size=14)
            ]
            is loaded_font
        )


class TestFontCache:
    """Each font is loaded once per name and size."""

    def test_a_font_test_starts_with_the_front_end_probe_already_run(self):
        """The fonts conftest warms the probe, so no test counts its font loads as loads.

        Regression: the same-name test failed alone (2 + 3 constructor calls instead of 1)
        because the first lookup in the process ran the probe, which opens fonts itself.
        """
        assert front_end_capabilities.cache_info().currsize == 1

    @pytest.mark.parametrize('font_system', ['freetype', 'pygame'])
    def test_the_same_name_and_size_returns_the_cached_font(self, font_system, mocker):
        file_font = mocker.spy(pygame.freetype, 'Font')
        pygame_file_font = mocker.spy(pygame.font, 'Font')
        font_config = {'font_name': DEFAULT_FONT_NAME, 'font_size': 15}

        first_font = FontManager.get_font(font_system=font_system, font_config=dict(font_config))
        second_font = FontManager.get_font(font_system=font_system, font_config=dict(font_config))

        assert second_font is first_font
        assert file_font.call_count + pygame_file_font.call_count == 1

    def test_another_size_loads_another_font(self):
        small_font = FontManager.font({'font_name': DEFAULT_FONT_NAME, 'font_size': 10})
        large_font = FontManager.font({'font_name': DEFAULT_FONT_NAME, 'font_size': 30})

        assert small_font is not large_font
        assert small_font.size == 10
        assert large_font.size == 30

    def test_freetype_and_pygame_fonts_are_cached_apart(self):
        freetype_font = FontManager.get_font(font_system='freetype', font_config={})
        pygame_font = FontManager.get_font(font_system='pygame', font_config={})

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert isinstance(pygame_font, pygame.font.Font)


class TestFontManagerGetFont:
    """FontManager.get_font chooses the font system."""

    def test_get_font_explicit_freetype(self):
        loaded_font = FontManager.get_font(font_system='freetype')

        assert isinstance(loaded_font, pygame.freetype.Font)

    def test_get_font_explicit_pygame(self):
        loaded_font = FontManager.get_font(font_system='pygame')

        assert isinstance(loaded_font, pygame.font.Font)

    def test_get_font_default_uses_options(self):
        FontManager.OPTIONS['font_system'] = 'pygame'

        loaded_font = FontManager.get_font(font_system=None, font_config={'font_size': 22})

        assert isinstance(loaded_font, pygame.font.Font)
        assert loaded_font.size(SAMPLE_TEXT) == rendered_size(font_file=DEFAULT_FONT_FILE, size=22)

    def test_get_font_freetype_fallback_on_error(self, mocker):
        """When freetype cannot load the font, get_font falls back to pygame.font."""
        mocker.patch.object(pygame.freetype, 'Font', side_effect=OSError('unreadable font'))

        FontManager.OPTIONS['font_system'] = 'freetype'
        loaded_font = FontManager.get_font(font_system=None, font_config={'font_size': 17})

        assert isinstance(loaded_font, pygame.font.Font)
        assert loaded_font.size(SAMPLE_TEXT) == rendered_size(font_file=DEFAULT_FONT_FILE, size=17)


class TestFontManagerSetGetFontSystem:
    """Test FontManager.set_font_system and get_font_system methods."""

    def test_set_font_system_freetype(self):
        """Test set_font_system with 'freetype'."""
        FontManager.set_font_system('freetype')
        assert FontManager.OPTIONS['font_system'] == 'freetype'

    def test_set_font_system_pygame(self):
        """Test set_font_system with 'pygame'."""
        FontManager.set_font_system('pygame')
        assert FontManager.OPTIONS['font_system'] == 'pygame'

    def test_get_font_system_freetype(self):
        """Test get_font_system returns 'freetype' when the option says so."""
        FontManager.OPTIONS['font_system'] = 'freetype'
        assert FontManager.get_font_system() == 'freetype'

    def test_get_font_system_pygame(self):
        """Test get_font_system returns 'pygame' when the option says so."""
        FontManager.OPTIONS['font_system'] = 'pygame'
        assert FontManager.get_font_system() == 'pygame'

    def test_get_font_system_default(self):
        """Test get_font_system returns 'auto', the default, when OPTIONS is empty."""
        assert FontManager.get_font_system() == 'auto'

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_the_font_system_is_recorded_in_one_key_only(self, font_system):
        """Gap: set_font_system also wrote a use_freetype bool, which could contradict it.

        A bool cannot say `auto`, and the engine-context isolation check read the pair. The
        context's options hold exactly one key that names the font system.
        """
        FontManager.set_font_system(font_system=font_system)

        assert dict(FontManager.OPTIONS) == {'font_system': font_system}
        assert FontManager.get_font_system() == font_system

    def test_each_context_has_its_own_font_system(self):
        """One context's font system never changes another's (audit C13)."""
        first = EngineContext(name='first')
        second = EngineContext(name='second')
        with first.active():
            FontManager.set_font_system(font_system='freetype')
        with second.active():
            second_system = FontManager.get_font_system()
        with first.active():
            first_system = FontManager.get_font_system()

        assert first_system == 'freetype'
        assert second_system == 'auto'


class TestFontManagerCompareFontSystems:
    """FontManager.compare_font_systems renders the same text with both systems."""

    def test_compare_font_systems_renders_with_both(self):
        comparison = FontManager.compare_font_systems(text='Test', size=55)

        assert comparison['pygame']['type'] == 'pygame.font.Font'
        assert comparison['freetype']['type'] == 'pygame.freetype.Font'
        assert isinstance(comparison['pygame']['font'], pygame.font.Font)
        assert isinstance(comparison['freetype']['font'], pygame.freetype.Font)
        for system in ('pygame', 'freetype'):
            surface = comparison[system]['surface']
            assert isinstance(surface, pygame.Surface)
            assert comparison[system]['size'] == surface.get_size()
            assert surface.get_width() > 0


class TestFontManagerPygameFontFallback:
    """FontManager.pygame_font falls back to the bundled Vera when SysFont fails."""

    @pytest.mark.parametrize('system_font_error', [TypeError, FileNotFoundError])
    def test_pygame_font_fallback_to_default(self, mocker, system_font_error):
        """Gap: the fallback was pygame's own freesansbold, not the face of all other text."""
        real_font_class = pygame.font.Font
        mocker.patch.object(pygame.font, 'SysFont', side_effect=system_font_error('no font'))
        file_font = mocker.spy(pygame.font, 'Font')

        loaded_font = FontManager.pygame_font({'font_name': 'nonexistent_font', 'font_size': 16})

        file_font.assert_called_once_with(DEFAULT_FONT_FILE, 16)
        assert isinstance(loaded_font, real_font_class)
        reference = pygame.font.Font(DEFAULT_FONT_FILE, 16)
        assert loaded_font.size(SAMPLE_TEXT) == reference.size(SAMPLE_TEXT)


class TestFontProxy:
    """FontManager.FontProxy forwards font events to the game."""

    def test_font_changed_event_reaches_the_game(self, mocker):
        game = mocker.Mock()
        proxy = FontManager.FontProxy(game=game)
        event = mocker.Mock(name='font_changed_event')

        proxy.on_font_changed_event(event)

        game.on_font_changed_event.assert_called_once_with(event)


class TestFontManagerInit:
    """FontManager copies the engine's font options."""

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_options_are_copied_from_the_game(self, font_system):
        parser = FontManager.args(argparse.ArgumentParser())
        engine_options = vars(
            parser.parse_args(['--font-name', 'courier', '--font-system', font_system])
        )

        manager = FontManager(game=types.SimpleNamespace(engine_options=engine_options))

        assert FontManager.OPTIONS['font_name'] == 'courier'
        assert FontManager.OPTIONS['font_size'] == 14
        assert FontManager.OPTIONS['font_system'] == font_system
        assert pygame.freetype in manager.proxies


class TestFontManagerBuiltInFallback:
    """The built-in fallback (used by PyInstaller-packaged games) loads the bundled Vera.ttf."""

    @pytest.mark.parametrize('system_font_error', [TypeError, FileNotFoundError])
    def test_fallback_loads_the_bundled_font(self, mocker, system_font_error):
        """When SysFont fails, a real freetype font is loaded from the bundled file."""
        mocker.patch.object(pygame.freetype, 'SysFont', side_effect=system_font_error('no font'))

        loaded_font = FontManager.font({'font_name': 'missing_font', 'font_size': 16})

        assert isinstance(loaded_font, pygame.freetype.Font)
        assert Path(loaded_font.path) == DEFAULT_FONT_FILE

    def test_fallback_keeps_the_requested_size(self, mocker):
        mocker.patch.object(pygame.freetype, 'SysFont', side_effect=TypeError('no font'))

        loaded_font = FontManager.font({'font_name': 'missing_font', 'font_size': 16})

        assert loaded_font.size == 16


class TestFontManagerArgs:
    """Test FontManager.args class method."""

    def test_args_adds_font_system_argument(self):
        """Test args method adds --font-system argument."""
        parser = argparse.ArgumentParser()
        result = FontManager.args(parser)
        assert result is parser

        # Parse with --font-system
        args = result.parse_args(['--font-system', 'pygame'])
        assert args.font_system == 'pygame'

        args = result.parse_args(['--font-system', 'freetype'])
        assert args.font_system == 'freetype'

    def test_args_adds_font_dpi_argument(self):
        """Test args method adds --font-dpi argument."""
        parser = argparse.ArgumentParser()
        result = FontManager.args(parser)

        args = result.parse_args(['--font-dpi', '96'])
        assert args.font_dpi == 96

    def test_every_font_option_has_help(self):
        """No font option is listed bare in --help."""
        parser = FontManager.args(argparse.ArgumentParser())

        options_without_help = [
            action.option_strings for action in parser._actions if not action.help
        ]

        assert options_without_help == []

    @pytest.mark.parametrize(('destination', 'default'), [('font_size', 14), ('font_dpi', 72)])
    def test_the_size_and_dpi_help_name_their_defaults(self, destination, default):
        parser = FontManager.args(argparse.ArgumentParser())
        option = next(action for action in parser._actions if action.dest == destination)

        assert option.default == default
        assert str(option.help).endswith('(default: %(default)s)')

    @pytest.mark.parametrize('destination', ['font_bold', 'font_italic', 'font_antialias'])
    def test_no_style_flag_says_it_is_unused(self, destination):
        """The style flags are read now (BUGS.md #210), so their help no longer says otherwise."""
        parser = FontManager.args(argparse.ArgumentParser())
        style_flag = next(action for action in parser._actions if action.dest == destination)

        assert 'not used' not in str(style_flag.help)

    def test_antialiasing_is_on_unless_turned_off(self):
        parser = FontManager.args(argparse.ArgumentParser())

        assert parser.parse_args([]).font_antialias is True
        assert parser.parse_args(['--font-antialias']).font_antialias is True
        assert parser.parse_args(['--no-font-antialias']).font_antialias is False

    def test_font_name_defaults_to_the_bundled_vera(self):
        parser = FontManager.args(argparse.ArgumentParser())

        assert parser.parse_args([]).font_name == DEFAULT_FONT_NAME
        assert parser.parse_args(['--font-name', 'arial']).font_name == 'arial'


class TestInputBoxFont:
    """ui.inputs.InputBox draws its text with the bundled Vera, not a system font."""

    @pytest.fixture
    def display(self):
        """A real display surface (InputBox converts its image for the display).

        Returns:
            The display surface.

        """
        if not pygame.get_init():
            pygame.init()
        return set_display_mode(size=(320, 240))

    def test_input_box_loads_no_system_font(self, display, fontconfig_unavailable):
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            input_box = InputBox(x=10, y=20, width=200, height=30, text=SAMPLE_TEXT)

        fontconfig_unavailable.assert_not_called()
        assert input_box.text_image.get_size() == rendered_size(
            font_file=DEFAULT_FONT_FILE, size=14
        )

    def test_input_box_font_comes_from_the_font_manager(self, display):
        input_box = InputBox(x=10, y=20, width=200, height=30)

        assert input_box.font is bundled_font(bold=False, size=14, relative=True)
        # Under the default (auto) the box draws with the cached pygame.font font itself
        assert (
            input_box.font.font
            is FontManager._font_cache[
                'pygame_' + cache_key(font_name=DEFAULT_FONT_NAME, font_size=14)
            ]
        )


def engine_font_manager(*arguments: str) -> FontManager:
    """Return a FontManager whose options come from parsing the given command line.

    Args:
        *arguments: The command-line arguments.

    Returns:
        The font manager (FontManager.OPTIONS now holds the parsed options).

    """
    parser = FontManager.args(argparse.ArgumentParser())
    engine_options = vars(parser.parse_args(list(arguments)))
    return FontManager(game=types.SimpleNamespace(engine_options=engine_options))


class TestFontStyleOptions:
    """The font style and resolution options reach the fonts (BUGS.md #210)."""

    def test_the_default_style_matches_the_font_systems_own(self):
        engine_font_manager()

        freetype_font = FontManager.get_font(font_system='freetype')
        pygame_font = FontManager.get_font(font_system='pygame')

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert (freetype_font.strong, freetype_font.oblique) == (False, False)
        assert freetype_font.antialiased is True
        assert freetype_font.resolution == BASE_FONT_DPI
        assert isinstance(pygame_font, pygame.font.Font)
        assert (pygame_font.get_bold(), pygame_font.get_italic()) == (False, False)
        assert pygame_font.size(SAMPLE_TEXT) == rendered_size(font_file=DEFAULT_FONT_FILE, size=14)

    def test_options_without_the_style_options_get_the_defaults(self):
        """A game whose options lack the style options gets antialiased, upright, regular text."""
        FontManager(
            game=types.SimpleNamespace(
                engine_options={'font_name': DEFAULT_FONT_NAME, 'font_size': 14}
            )
        )

        freetype_font = FontManager.get_font(font_system='freetype')

        assert FontManager.OPTIONS['font_antialias'] is True
        assert isinstance(freetype_font, pygame.freetype.Font)
        assert freetype_font.antialiased is True
        assert (freetype_font.strong, freetype_font.oblique) == (False, False)
        assert freetype_font.resolution == BASE_FONT_DPI

    def test_bold_and_italic_reach_both_font_systems(self):
        engine_font_manager('--font-bold', '--font-italic')

        freetype_font = FontManager.get_font(font_system='freetype')
        pygame_font = FontManager.get_font(font_system='pygame')

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert (freetype_font.strong, freetype_font.oblique) == (True, True)
        assert isinstance(pygame_font, pygame.font.Font)
        assert (pygame_font.get_bold(), pygame_font.get_italic()) == (True, True)

    def test_no_antialias_reaches_freetype_fonts(self):
        engine_font_manager('--no-font-antialias')

        freetype_font = FontManager.get_font(font_system='freetype')

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert freetype_font.antialiased is False

    def test_the_dpi_scales_both_font_systems_alike(self):
        engine_font_manager('--font-dpi', '144')

        freetype_font = FontManager.get_font(font_system='freetype')
        pygame_font = FontManager.get_font(font_system='pygame')

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert freetype_font.resolution == 144
        assert isinstance(pygame_font, pygame.font.Font)
        assert pygame_font.size(SAMPLE_TEXT) == rendered_size(font_file=DEFAULT_FONT_FILE, size=28)

    def test_a_font_a_caller_configures_gets_the_engine_style(self):
        """A configuration naming only a font and size still follows --font-bold."""
        engine_font_manager('--font-bold')

        freetype_font = FontManager.font({'font_name': DEFAULT_FONT_NAME, 'font_size': 20})

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert freetype_font.strong is True

    def test_a_configured_style_overrides_the_engine_option(self):
        engine_font_manager('--font-bold')

        freetype_font = FontManager.font({'font_name': DEFAULT_FONT_NAME, 'font_bold': False})

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert freetype_font.strong is False

    def test_a_system_font_keeps_the_dpi(self, fake_system_fonts):
        engine_font_manager('--font-dpi', '96')

        freetype_font = FontManager.font({'font_name': FAKE_SYSTEM_FONT_NAME, 'font_size': 18})

        assert isinstance(freetype_font, pygame.freetype.Font)
        assert Path(freetype_font.path) == FAKE_SYSTEM_FONT_FILE
        assert freetype_font.resolution == 96

    @pytest.mark.parametrize(
        'style',
        [{'font_bold': True}, {'font_italic': True}, {'font_antialias': False}, {'font_dpi': 96}],
    )
    def test_another_style_loads_another_font(self, style):
        """The cache key holds every style option, so a style change never reuses a font."""
        plain_font = FontManager.font({'font_name': DEFAULT_FONT_NAME, 'font_size': 14})
        styled_font = FontManager.font({'font_name': DEFAULT_FONT_NAME, 'font_size': 14, **style})

        assert styled_font is not plain_font

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_loading_leaves_the_configuration_unchanged(self, font_system):
        """A configuration's missing keys are filled in a copy, not written into it."""
        font_config = {'font_size': 12}

        FontManager.get_font(font_system=font_system, font_config=font_config)

        assert font_config == {'font_size': 12}


class TestTheAntialiasSetting:
    """FontManager.antialias() carries --font-antialias to pygame.font's render calls."""

    @pytest.fixture
    def display(self):
        """A real display surface (sprites convert their images for it).

        Returns:
            The display surface.

        """
        if not pygame.get_init():
            pygame.init()
        return set_display_mode(size=(320, 240))

    def test_antialiasing_is_on_without_engine_options(self):
        assert FontManager.antialias() is True

    def test_the_setting_follows_the_engine_option(self):
        engine_font_manager('--no-font-antialias')

        assert FontManager.antialias() is False

    @pytest.mark.parametrize('antialias', [True, False])
    def test_the_game_over_text_follows_the_setting(self, display, antialias):
        """The game-over scene's text used to be antialiased whatever the option said."""
        FontManager.OPTIONS['font_antialias'] = antialias
        # The reference is pygame.font's own render, which `auto` must reproduce byte for byte
        expected_text = pygame.font.Font(bundled_font_path(font_name='VeraBd'), 30).render(
            'GAME OVER', antialias, (255, 0, 0)
        )

        text_sprite = CenteredLineSprite('GAME OVER', (160, 120), color=(255, 0, 0), font_size=30)

        assert pygame.image.tobytes(text_sprite.image, 'RGBA') == pygame.image.tobytes(
            expected_text, 'RGBA'
        )


def rendered_bytes(surface: pygame.Surface) -> bytes:
    """Return a surface's pixels as RGBA bytes, whatever its pixel format.

    Returns:
        The bytes.

    """
    return pygame.image.tobytes(surface, 'RGBA')


class TestBundledTextHelpers:
    """bundled_font, fitted_font and render_line: the text helpers games share."""

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    @pytest.mark.parametrize(('bold', 'font_name'), [(True, 'VeraBd'), (False, 'Vera')])
    def test_a_bundled_font_is_vera_bold_or_vera_at_the_size_asked(
        self, bold, font_name, font_system
    ):
        FontManager.set_font_system(font_system=font_system)
        font = bundled_font(bold=bold, size=20)
        reference = pygame.font.Font(bundled_font_path(font_name=font_name), 20)

        assert font.point_size == 20
        assert font.size('Glitchy')[0] == reference.size('Glitchy')[0]
        if font_system == 'pygame':
            # pygame.font draws what it always drew (only the line's padding is new)
            assert rendered_bytes(
                font.render('Glitchy', antialias=True, color=(255, 255, 255)).subsurface((
                    0,
                    0,
                    *reference.size('Glitchy'),
                ))
            ) == rendered_bytes(reference.render('Glitchy', antialias=True, color=(255, 255, 255)))

    def test_a_bundled_font_is_cached(self):
        """Asking twice gives the same font: no site builds one per call."""
        assert bundled_font(bold=True, size=20) is bundled_font(bold=True, size=20)
        assert bundled_font(bold=True, size=20) is not bundled_font(bold=False, size=20)

    @pytest.mark.parametrize('font_dpi', [72, 96, 144])
    def test_a_bundled_font_follows_font_dpi(self, mocker, font_dpi):
        """--font-dpi scales the size as it does for every FontManager font (gap: it ignored it)."""
        mocker.patch.dict(FontManager.OPTIONS, {'font_dpi': font_dpi})

        font = bundled_font(bold=False, size=20)

        assert font.point_size == round(20 * font_dpi / BASE_FONT_DPI)

    @pytest.mark.parametrize(('font_size', 'expected_size'), [(14, 20), (28, 40), (7, 10)])
    def test_a_relative_size_follows_font_size(self, mocker, font_size, expected_size):
        mocker.patch.dict(FontManager.OPTIONS, {'font_size': font_size})

        assert bundled_font(bold=False, size=20, relative=True).point_size == expected_size
        assert bundled_font(bold=False, size=20).point_size == 20

    @pytest.mark.parametrize(
        ('font_name', 'bold', 'file_name'),
        [
            ('Vera', True, 'VeraBd'),
            ('VeraBd', False, 'VeraBd'),
            ('VeraIt', True, 'VeraBI'),
            ('VeraIt', False, 'VeraIt'),
        ],
    )
    def test_a_bundled_font_follows_font_name(self, mocker, font_name, bold, file_name):
        mocker.patch.dict(FontManager.OPTIONS, {'font_name': font_name})
        reference = pygame.font.Font(bundled_font_path(font_name=file_name), 20)

        font = bundled_font(bold=bold, size=20)

        assert font.size('Glitchy Games') == (
            reference.size('Glitchy Games')[0],
            reference.get_height(),
        )

    @pytest.mark.parametrize('bold', [True, False])
    @pytest.mark.parametrize(
        ('font_options', 'file_name'),
        [
            ({'font_bold': True}, 'VeraBd'),
            ({'font_italic': True}, 'VeraIt'),
            ({'font_bold': True, 'font_italic': True}, 'VeraBI'),
        ],
    )
    def test_global_bold_and_italic_pick_the_real_face_not_a_synthetic_one(
        self, mocker, bold, font_options, file_name
    ):
        """Gap: under --font-bold a site asking bold=False got Vera emboldened by SDL_ttf."""
        mocker.patch.dict(FontManager.OPTIONS, font_options)
        loader = mocker.spy(FontManager, 'text_font')
        font = bundled_font(bold=bold, size=20)
        wanted = bold or font_options.get('font_bold', False)
        face = (
            'VeraBI'
            if wanted and font_options.get('font_italic')
            else ('VeraBd' if wanted else file_name)
        )
        reference = pygame.font.Font(bundled_font_path(font_name=face), 20)

        assert font.size('Glitchy Games')[0] == reference.size('Glitchy Games')[0]
        # The face is the file; FontManager is asked for no further embolden or slant
        loaded = loader.call_args.kwargs['font_config']
        assert loaded['font_name'] == face
        assert loaded['font_bold'] is False
        assert loaded['font_italic'] is False

    def test_a_system_font_name_is_asked_bold_through_the_style(self, mocker, fake_system_fonts):
        mocker.patch.dict(FontManager.OPTIONS, {'font_name': FAKE_SYSTEM_FONT_NAME})
        spy = mocker.spy(FontManager, 'text_font')

        bundled_font(bold=True, size=20)

        assert spy.call_args.kwargs['font_config']['font_bold'] is True

    @pytest.mark.parametrize('bold', [True, False])
    @pytest.mark.parametrize('width', [60, 150, 400])
    def test_a_fitted_font_is_the_largest_size_in_which_every_text_fits(self, bold, width):
        texts = ('GAME OVER', 'Press Space')
        largest = 48

        font = fitted_font(texts=texts, width=width, largest=largest, bold=bold)

        size = font.point_size
        assert all(font.size(text)[0] <= width for text in texts)
        assert SMALLEST_FONT_SIZE < size <= largest
        if size < largest:
            larger = bundled_font(bold=bold, size=size + 1)
            assert any(larger.size(text)[0] > width for text in texts)

    def test_a_fitted_font_is_the_largest_asked_when_everything_fits(self):
        assert fitted_font(texts=('Hi',), width=640, largest=48).point_size == 48

    def test_a_fitted_font_never_gets_smaller_than_the_smallest_size(self):
        assert fitted_font(texts=('GAME OVER',), width=1, largest=48).point_size == 8
        assert SMALLEST_FONT_SIZE == 8

    def test_a_text_that_would_fit_only_below_the_smallest_size_still_gets_the_smallest(self):
        """Too wide at 8 but narrow enough at 7: the font is 8, never 7."""
        text = 'GAME OVER, PRESS SPACE'
        width = bundled_font(bold=True, size=SMALLEST_FONT_SIZE - 1).size(text)[0]
        assert bundled_font(bold=True, size=SMALLEST_FONT_SIZE).size(text)[0] > width

        assert fitted_font(texts=(text,), width=width, largest=48).point_size == 8

    def test_a_text_that_fits_only_at_the_smallest_size_gets_it(self):
        """The search stops above SMALLEST_FONT_SIZE; the floor still returns that size."""
        width = bundled_font(bold=True, size=SMALLEST_FONT_SIZE).size('GAME OVER')[0]

        assert fitted_font(texts=('GAME OVER',), width=width, largest=48).point_size == 8

    def test_no_texts_fit_at_the_largest_size(self):
        """With nothing to fit, every text fits: the largest size (pinned, as both games had it)."""
        assert fitted_font(texts=(), width=10, largest=30).point_size == 30

    def test_a_fitted_font_is_bold_unless_asked_otherwise(self):
        texts = ('Zombies',)
        bold = fitted_font(texts=texts, width=640, largest=24)
        regular = fitted_font(texts=texts, width=640, largest=24, bold=False)

        assert rendered_bytes(
            bold.render('Zombies', antialias=True, color=(0, 0, 0))
        ) == rendered_bytes(
            bundled_font(bold=True, size=24).render('Zombies', antialias=True, color=(0, 0, 0))
        )
        assert rendered_bytes(
            regular.render('Zombies', antialias=True, color=(0, 0, 0))
        ) == rendered_bytes(
            bundled_font(bold=False, size=24).render('Zombies', antialias=True, color=(0, 0, 0))
        )

    @pytest.mark.parametrize('arguments', [(), ('--no-font-antialias',)])
    def test_a_rendered_line_follows_the_antialias_setting(self, arguments):
        engine_font_manager(*arguments)
        font = bundled_font(bold=True, size=18)

        line = render_line(font=font, text='Score 120', color=(255, 200, 0))

        expected = font.render('Score 120', antialias=not arguments, color=(255, 200, 0))
        assert rendered_bytes(line) == rendered_bytes(expected)
        # pygame gives an antialiased line per-pixel alpha, a hard-edged one a color key
        assert bool(line.get_flags() & pygame.SRCALPHA) is not arguments

    def test_a_rendered_line_follows_the_context_it_is_rendered_in(self):
        """An inner game (an Arcade tile) renders with its own context's antialias setting."""
        font = bundled_font(bold=True, size=18)
        inner = EngineContext(name='inner')
        with inner.active():
            engine_font_manager('--no-font-antialias')
            inner_line = render_line(font=font, text='Lives 3', color=(255, 255, 255))
        outer_line = render_line(font=font, text='Lives 3', color=(255, 255, 255))

        assert rendered_bytes(inner_line) == rendered_bytes(
            font.render('Lives 3', antialias=False, color=(255, 255, 255))
        )
        assert rendered_bytes(outer_line) == rendered_bytes(
            font.render('Lives 3', antialias=True, color=(255, 255, 255))
        )


class TestLinesShareABaseline:
    """level_on_line_box, pad_to_line_height and TextFont keep every line's baseline in place."""

    @staticmethod
    def baseline_from_center(*, surface, letter_rows):
        """Return the first letter's bottom row minus the surface's center row.

        Returns:
            float: The distance, the same for every line of one font when baselines are shared.
        """
        bottom = max(
            y
            for x in range(letter_rows)
            for y in range(surface.get_height())
            if surface.get_at((x, y)).a > 128
        )
        return bottom - surface.get_height() / 2

    @pytest.mark.parametrize('size', [14, 20])
    def test_accented_capitals_keep_their_top_row_and_their_baseline(self, size):
        """Gap: the box was exactly ascender + descender, so 'ÀÉÇ' lost its top row.

        On Vera 14 it rises 14 above the baseline, the ascender 13; growing the box one-sided
        would move the baseline, so it grows equally above and below.
        """
        font = FontManager.font({'font_name': 'Vera', 'font_size': size})
        assert isinstance(font, pygame.freetype.Font)
        plain_ink, _ = font.render('AEC', fgcolor=(255, 255, 255))
        accented_ink, _accented_rect = font.render('ÀÉÇ', fgcolor=(255, 255, 255))

        plain = level_on_line_box(font=font, text='AEC', ink_surface=plain_ink)
        accented = level_on_line_box(font=font, text='ÀÉÇ', ink_surface=accented_ink)

        lit = pygame.mask.from_surface(accented, threshold=1).count()
        assert lit == pygame.mask.from_surface(accented_ink, threshold=1).count()
        assert accented.get_height() >= plain.get_height()
        assert self.baseline_from_center(surface=accented, letter_rows=3) == (
            self.baseline_from_center(surface=plain, letter_rows=3)
        )

    def test_a_pygame_render_taller_than_the_line_keeps_its_ink_and_its_baseline(self, mocker):
        """Gap: the padding assumed a render never exceeds get_height() + 1 (a system font may)."""
        font = mocker.Mock()
        font.get_height.return_value = 10  # the line is 11
        standard = pygame.Surface((8, 11), pygame.SRCALPHA)
        standard.fill((255, 255, 255, 255), (0, 0, 8, 8))  # ink rows 0-7: the baseline row is 7
        tall = pygame.Surface((8, 17), pygame.SRCALPHA)
        tall.fill((255, 255, 255, 255), (0, 0, 8, 8))  # the same ink, more below it

        padded_standard = pad_to_line_height(font=font, text_surface=standard)
        padded_tall = pad_to_line_height(font=font, text_surface=tall)

        assert padded_standard is standard
        assert padded_tall.get_height() >= tall.get_height()
        assert pygame.mask.from_surface(padded_tall, threshold=1).count() == 8 * 8
        assert self.baseline_from_center(surface=padded_tall, letter_rows=4) == (
            self.baseline_from_center(surface=padded_standard, letter_rows=4)
        )

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_text_font_lines_of_different_letters_share_a_baseline(self, font_system):
        FontManager.set_font_system(font_system=font_system)
        font = bundled_font(bold=True, size=20)

        plain = font.render('Sale', antialias=True, color=(255, 255, 255))
        descending = font.render('Sgyp', antialias=True, color=(255, 255, 255))

        assert plain.get_height() == descending.get_height() == font.size('Sale')[1]
        assert self.baseline_from_center(surface=plain, letter_rows=5) == (
            self.baseline_from_center(surface=descending, letter_rows=5)
        )

    def test_the_freetype_line_has_the_layout_pygame_font_gave_it(self):
        """Replays record text sprites' rects: the freetype system lays out as pygame.font did."""
        FontManager.set_font_system(font_system='freetype')
        font = bundled_font(bold=False, size=14)
        reference = pygame.font.Font(DEFAULT_FONT_FILE, 14)

        for text in ('SCORE', '1/1', 'Press SPACE to start', ''):
            assert font.size(text) == (reference.size(text)[0], reference.get_height())
        assert font.get_ascent() == reference.get_ascent()


@pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
class TestEngineSitesFollowTheFontSystem:
    """Gap: every bundled_font site drew with pygame.font whatever --font-system said."""

    @staticmethod
    def drew_text(surface):
        """Return whether a surface has text-colored pixels.

        Returns:
            bool: True when any pixel is lit.
        """
        return pygame.mask.from_threshold(surface, (255, 255, 255), (60, 60, 60, 255)).count() > 0

    def test_bundled_font_is_the_selected_system(self, font_system):
        FontManager.set_font_system(font_system=font_system)

        font = bundled_font(bold=True, size=20)

        assert font.is_freetype is (font_system == 'freetype')
        assert self.drew_text(font.render('Hi', antialias=True, color=(255, 255, 255)))

    def test_the_pause_and_replay_screens(self, font_system, mocker):
        from glitchygames.replay.controls import ReplayStartScreen
        from glitchygames.ui import message_screen

        FontManager.set_font_system(font_system=font_system)
        spy = mocker.spy(message_screen, 'render_line')

        for screen_class in (message_screen.MessageScreen, ReplayStartScreen):
            screen = screen_class()
            screen.render(backdrop=pygame.Surface((400, 300)))

        assert all(
            call.kwargs['font'].is_freetype is (font_system == 'freetype')
            for call in spy.call_args_list
        )
        assert len(spy.call_args_list) >= 3

    def test_game_over_lines(self, font_system, display_for_sprites):
        FontManager.set_font_system(font_system=font_system)

        line = CenteredLineSprite('GAME OVER', (160, 120), color=(255, 255, 255), font_size=30)

        assert self.drew_text(line.image)
        expected_width, expected_height = bundled_font(bold=True, size=30, relative=True).size(
            'GAME OVER'
        )
        if font_system == 'freetype':
            # freetype's ink may need more room than pygame.font's advance (never clipped)
            assert line.image.get_width() >= expected_width
            assert line.image.get_height() >= expected_height
        else:
            assert line.image.get_size() == (expected_width, expected_height)

    def test_a_game_over_line_in_a_font_the_caller_gives(self, font_system, display_for_sprites):
        """A game's own face (a declared catalog font) draws the line: that font's render."""
        FontManager.set_font_system(font_system=font_system)
        font = FontManager.text_font(
            font_config={'font_name': 'press-start-2p-regular', 'font_size': 16}
        )

        line = CenteredLineSprite('GAME OVER', (160, 120), color=(255, 255, 255), font=font)

        expected = render_line(font=font, text='GAME OVER', color=(255, 255, 255))
        assert rendered_bytes(line.image) == rendered_bytes(expected)
        assert line.rect.center == (160, 120)

    def test_the_debug_font(self, font_system):
        FontManager.set_font_system(font_system=font_system)

        font = load_debug_font()

        assert font.is_freetype is (font_system == 'freetype')

    def test_the_tab_labels(self, font_system, display_for_sprites):
        from glitchygames.ui import TabControlSprite

        FontManager.set_font_system(font_system=font_system)
        tab_control = TabControlSprite(x=0, y=0, width=100, height=30, parent=QuietTabParent())

        tab_control.update()

        tab_font = required(tab_control._tab_font, what="the tab control's font")
        assert tab_font.is_freetype is (font_system == 'freetype')

    def test_the_input_box(self, font_system, display_for_sprites):
        FontManager.set_font_system(font_system=font_system)

        input_box = InputBox(x=0, y=0, width=200, height=20, text='Test')
        input_box.update()

        assert input_box.font.is_freetype is (font_system == 'freetype')
        assert self.drew_text(input_box.image)


@pytest.fixture
def display_for_sprites():
    """A real display surface (sprites convert their images for it).

    Returns:
        The display surface.
    """
    if not pygame.get_init():
        pygame.init()
    return set_display_mode(size=(320, 240))


class TestTextFontCalls:
    """TextFont's remaining calls, and the system-font branches of bundled_font."""

    def test_the_line_size_is_the_line_height(self):
        font = bundled_font(bold=False, size=14)

        assert font.get_linesize() == font.get_height()

    def test_measures_are_remembered_and_forgotten_past_the_limit(self, mocker):
        font = bundled_font(bold=False, size=12)
        mocker.patch('glitchygames.fonts.font_manager.MEASURES_KEPT', 2)

        for text in ('Sale', 'Sgyp', 'Sale', 'Sgyp', 'third'):
            font.size(text)

        assert set(font._measures) == {'third'}

    def test_a_system_font_not_asked_bold_is_not_made_bold(self, mocker, fake_system_fonts):
        mocker.patch.dict(FontManager.OPTIONS, {'font_name': FAKE_SYSTEM_FONT_NAME})
        loader = mocker.spy(FontManager, 'text_font')

        bundled_font(bold=False, size=20)

        assert 'font_bold' not in loader.call_args.kwargs['font_config']


INK_TEXTS = ('', 'jump', 'ÀÉÇ', 'Test', 'Time: 0.0', 'Press SPACE to start', 'gyp')
BUNDLED_FACE_NAMES = ('Vera', 'VeraBd', 'VeraIt', 'VeraBI')


def lit_pixels(surface):
    """Return a surface's lit pixels, cropped to their bounding box: the alpha values and the box.

    Returns:
        tuple: (alpha rows as bytes, width, height); empty text gives ((), 0, 0).
    """
    bounds = pygame.mask.from_surface(surface, threshold=0).get_bounding_rects()
    if not bounds:
        return (), 0, 0
    box = bounds[0].unionall(bounds[1:])
    alpha = pygame.surfarray.array_alpha(surface)[box.left : box.right, box.top : box.bottom]
    return alpha.tobytes(), box.width, box.height


class TestTextNeverLosesInk:
    """The invariant: a TextFont's lit pixels are the underlying font's own, whatever the text.

    Gap: freetype does not kern as SDL_ttf does, and its ink sits at its left bearing, so a
    surface made as wide as pygame.font's advance cut glyphs off ('Test' at 14 lost 5 pixels;
    1,138 face, size and text combinations lost ink over sizes 6-72).
    """

    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    @pytest.mark.parametrize('face', BUNDLED_FACE_NAMES)
    def test_every_pixel_the_font_draws_is_in_the_render(self, mocker, font_system, face):
        mocker.patch.dict(FontManager.OPTIONS, {'font_name': face})
        FontManager.set_font_system(font_system=font_system)
        white = (255, 255, 255)
        lost = []

        for size in range(6, 73):
            font = bundled_font(bold=False, size=size)
            for text in INK_TEXTS:
                if font.is_freetype:
                    own_render = cast('pygame.freetype.Font', font.font).render(
                        text, fgcolor=white
                    )[0]
                else:
                    own_render = font.font.render(text, antialias=True, color=white)
                if lit_pixels(font.render(text, antialias=True, color=white)) != (
                    lit_pixels(own_render)
                ):
                    lost.append((size, text))

        assert not lost, f'{face} under {font_system} lost ink in {len(lost)} cases: {lost[:5]}'


class TestAutoIsPygameFontByteForByte:
    """Under `auto` the text sites' pixels and rects are pygame.font's own, as before."""

    @pytest.mark.parametrize('face', BUNDLED_FACE_NAMES)
    def test_the_render_and_size_are_pygame_fonts_own(self, mocker, face):
        """Gap: an empty text came out 2 pixels taller than SDL's at 26 sizes, and accents grew."""
        mocker.patch.dict(FontManager.OPTIONS, {'font_name': face})
        FontManager.set_font_system(font_system='auto')
        differing = []

        for size in range(6, 73):
            font = bundled_font(bold=False, size=size)
            reference = pygame.font.Font(bundled_font_path(font_name=face), size)
            for text in INK_TEXTS:
                rendered = font.render(text, antialias=True, color=(255, 255, 255))
                expected = reference.render(text, antialias=True, color=(255, 255, 255))
                if (
                    pygame.image.tobytes(rendered, 'RGBA') != pygame.image.tobytes(expected, 'RGBA')
                    or rendered.get_size() != expected.get_size()
                    or font.size(text) != reference.size(text)
                    or font.get_height() != reference.get_height()
                    or font.get_ascent() != reference.get_ascent()
                ):
                    differing.append((size, text))

        assert not differing, f'{face}: {len(differing)} differ: {differing[:5]}'


class TestTheThreeFontSystems:
    """--font-system auto (the default), freetype and pygame."""

    def test_auto_is_the_default_and_all_three_parse(self):
        parser = FontManager.args(argparse.ArgumentParser())

        assert parser.parse_args([]).font_system == 'auto'
        assert [
            parser.parse_args(['--font-system', value]).font_system
            for value in ('auto', 'pygame', 'freetype')
        ] == ['auto', 'pygame', 'freetype']

    @pytest.mark.parametrize(
        ('font_system', 'widgets_use_freetype', 'sites_use_freetype', 'padded'),
        [
            ('auto', True, False, False),
            ('freetype', True, True, False),
            ('pygame', False, False, True),
        ],
    )
    def test_each_value_picks_the_renderer_of_widgets_and_of_text_sites(
        self, font_system, widgets_use_freetype, sites_use_freetype, padded
    ):
        """auto: widgets freetype, text sites pygame.font as always; the others force both."""
        engine_font_manager('--font-system', font_system)

        widget_font = FontManager.get_font()
        site_font = bundled_font(bold=False, size=14)

        assert hasattr(widget_font, 'render_to') is widgets_use_freetype
        assert site_font.is_freetype is sites_use_freetype
        assert site_font.padded is padded
        assert FontManager.get_font_system() == font_system

    def test_an_engine_that_names_no_font_system_is_auto(self):
        font_manager = FontManager(
            game=types.SimpleNamespace(
                engine_options={'font_name': DEFAULT_FONT_NAME, 'font_size': 14}
            )
        )

        assert font_manager is not None
        assert FontManager.get_font_system() == 'auto'


# The scripts whose lines the shaping helper draws: ink_extent measures their characters but the
# presentation forms (U+FB1D-U+FEFF), which shaping never draws (it draws the font's own glyphs)
SHAPING_DRAWN_SCRIPTS = ('Arab', 'Hebr', 'Deva', 'Thai')
PRESENTATION_FORMS = range(0xFB1D, 0xFEFF + 1)
SHAPING_DRAWN_SCRIPT_TEXT = ''.join(
    chr(code)
    for script in SHAPING_DRAWN_SCRIPTS
    for first, last in SCRIPT_RANGES[script]
    for code in range(first, last + 1)
    if code not in PRESENTATION_FORMS
)
# The presentation forms SCRIPT_RANGES holds (detected, never measured)
PRESENTATION_FORMS_TEXT = ''.join(
    chr(code)
    for script in SHAPING_DRAWN_SCRIPTS
    for first, last in SCRIPT_RANGES[script]
    for code in range(first, last + 1)
    if code in PRESENTATION_FORMS
)
# The ranges ink_extent measures: Basic Latin, Latin-1, Latin Extended-A and -B, and Latin
# Extended Additional (Vietnamese stacked accents), then the shaping helper's scripts
MEASURED_TEXT = (
    ''.join(
        chr(code)
        for first, last in ((0x21, 0x7E), (0xA1, 0x24F), (0x1E00, 0x1EFF))
        for code in range(first, last + 1)
    )
    + SHAPING_DRAWN_SCRIPT_TEXT
)
# The fixture faces of scripts with marks above and below the line, and their scripts
STACKED_MARK_FACES = (
    pytest.param('noto-sans-thai-regular', 'Thai', id='thai'),
    pytest.param('noto-sans-devanagari-regular', 'Deva', id='devanagari'),
)


def test_the_measured_text_holds_every_character_of_the_shaping_helpers_scripts():
    """Arabic, Hebrew, Devanagari and Thai lines are drawn by pygame.font: all are measured."""
    assert set(SHAPING_DRAWN_SCRIPT_TEXT) <= set(INK_MEASURED_TEXT)
    assert set(INK_MEASURED_TEXT) == set(MEASURED_TEXT)
    assert PRESENTATION_FORMS_TEXT
    assert not set(PRESENTATION_FORMS_TEXT) & set(INK_MEASURED_TEXT)


def _shipped_face_files() -> list[Path]:
    """Return every face the engine ships (the core catalog's files, Vera) and the test fixtures.

    Returns:
        list[Path]: The font files, sorted.
    """
    files = set(BUNDLED_FONT_DIRECTORY.glob('*.ttf'))
    for catalog in (load_catalog(path=ENGINE_CATALOG_PATH), fixture_catalog()):
        for entry in catalog.fonts:
            files.update(
                path
                for font_file in entry.files
                if (path := catalog.bundled_path(file=font_file)) is not None
            )
    return sorted(files)


def test_ink_extent_reads_the_measured_text_when_called(mocker):
    """The forms invariant patches INK_MEASURED_TEXT: a patched text is what gets measured.

    Without this, a measurement that stopped reading the module's text would pass the invariant
    vacuously. 'a' alone reaches neither as high nor as low as the whole text on Vera.
    """
    font = cast('GameFont', pygame.freetype.Font(bundled_font_path(font_name='Vera'), 14))
    whole = ink_extent(font=font)
    mocker.patch.object(font_manager_module, 'INK_MEASURED_TEXT', 'a')

    only_a = ink_extent(font=font)

    assert only_a.rise < whole.rise
    assert only_a.drop < whole.drop


@pytest.mark.parametrize('font_system', ['freetype', 'pygame.font'])
@pytest.mark.parametrize('point_size', [14, 24])
@pytest.mark.parametrize('font_path', _shipped_face_files(), ids=lambda path: path.name)
def test_presentation_forms_add_no_ink_on_any_shipped_face(
    mocker, font_path, point_size, font_system
):
    """Invariant: measuring the presentation forms too changes no shipped face's extent.

    The forms are left out of INK_MEASURED_TEXT (shaping draws the font's own glyphs, not them);
    this holds that out to every face the engine ships and every fixture, in both font systems.
    """
    font = cast(
        'GameFont',
        pygame.freetype.Font(font_path, point_size)
        if font_system == 'freetype'
        else pygame.font.Font(font_path, point_size),
    )
    without_forms = ink_extent(font=font)
    mocker.patch.object(
        font_manager_module, 'INK_MEASURED_TEXT', INK_MEASURED_TEXT + PRESENTATION_FORMS_TEXT
    )

    assert ink_extent(font=font) == without_forms


@pytest.mark.parametrize(('font_id', 'script'), STACKED_MARK_FACES)
@pytest.mark.parametrize('point_size', [14, 24, 32])
def test_every_glyph_of_a_stacked_mark_face_fits_its_freetype_ink_extent(
    font_id, script, point_size
):
    """No Thai or Devanagari glyph (marks above and below included) reaches past the extent.

    The fixture faces are script subsets with no Latin glyph, so before their own scripts were
    measured the extent was their stated heights, which Devanagari's marks exceed.
    """
    font = pygame.freetype.Font(fixture_font_path(font_id=font_id), point_size)
    game_font = cast('GameFont', font)

    extent = ink_extent(font=game_font)

    measured = 0
    for first, last in SCRIPT_RANGES[script]:
        for code in range(first, last + 1):
            character = chr(code)
            if game_font.get_metrics(character)[0] is None:
                continue
            measured += 1
            ink = font.get_rect(character)
            assert ink.y <= extent.rise, character
            assert ink.height - ink.y <= extent.drop, character
    assert measured > 0, 'the face must have glyphs of its script'


@pytest.mark.parametrize(('font_id', 'script'), STACKED_MARK_FACES)
@pytest.mark.parametrize('point_size', [14, 24, 32])
def test_every_render_of_a_stacked_mark_face_fits_its_pygame_font_ink_extent(
    font_id, script, point_size
):
    """pygame.font's extent: the ascent, and no character's render taller than its height."""
    font = pygame.font.Font(fixture_font_path(font_id=font_id), point_size)

    extent = ink_extent(font=cast('GameFont', font))

    assert extent.rise == font.get_ascent()
    for first, last in SCRIPT_RANGES[script]:
        for code in range(first, last + 1):
            assert font.size(chr(code))[1] <= extent.height, chr(code)


def test_ink_extent_of_noto_sans_14_leaves_room_for_its_devanagari_marks():
    """Bundled Noto Sans holds the whole Devanagari block: its marks drop 7 below the baseline.

    Latin alone needs 17 and 5; the owner accepted the taller spacing (2026-12-05): a face that
    can draw Devanagari leaves room for its marks, on any build and for any text.
    """
    engine_catalog = load_catalog(path=ENGINE_CATALOG_PATH)
    entry = required(engine_catalog.entry(font_id='noto-sans-regular'), what='Noto Sans entry')
    font_path = required(engine_catalog.bundled_path(file=entry.files[0]), what='its bundled file')
    font = pygame.freetype.Font(font_path, 14)

    extent = ink_extent(font=cast('GameFont', font))

    assert (extent.rise, extent.drop) == (17, 7)


def test_ink_extent_of_vera_14_in_pygame_font_is_unchanged_by_scripts_it_lacks():
    """pygame.font draws a missing glyph as a box: Vera's Thai boxes leave its extent as it was.

    Vera 14's pygame.font extent: its ascent (13) and 'J's render, 5 below it (18 px).
    """
    font = pygame.font.Font(bundled_font_path(font_name='Vera'), 14)

    extent = ink_extent(font=cast('GameFont', font))

    assert (extent.rise, extent.drop, extent.height) == (13, 5, 18)


def test_ink_extent_of_vera_14_is_measured_not_stated():
    """Vera 14's real ink: 'A-grave' rises 14 above the baseline and 'J' drops 3 (17 px).

    The font states 16 (get_sized_height) and its glyph box 18; neither is the ink.
    """
    font = pygame.freetype.Font(bundled_font_path(font_name='Vera'), 14)

    extent = ink_extent(font=cast('GameFont', font))

    assert (extent.rise, extent.drop, extent.height) == (14, 3, 17)


@pytest.mark.parametrize('font_name', ['Vera', 'VeraBd', 'VeraIt', 'VeraBI', None])
@pytest.mark.parametrize('point_size', [10, 14, 24])
def test_every_measured_glyph_fits_the_freetype_ink_extent(font_name, point_size):
    """No glyph the font has in the measured ranges rises or drops past the extent.

    None is pygame's own default font, whose stated height (11 px at 10 points) is far short of
    its ink (18 px: 'A-ring' rises 13, 'G-cedilla' drops 5).
    """
    font_path = None if font_name is None else bundled_font_path(font_name=font_name)
    font = pygame.freetype.Font(font_path, point_size)
    # The protocol states what pygame does: no metrics (None) for a glyph the font lacks
    game_font = cast('GameFont', font)

    extent = ink_extent(font=game_font)

    for character in MEASURED_TEXT:
        if game_font.get_metrics(character)[0] is None:
            continue
        ink = font.get_rect(character)
        assert ink.y <= extent.rise, character
        assert ink.height - ink.y <= extent.drop, character


@pytest.mark.parametrize('point_size', [10, 14, 24])
def test_every_pygame_font_render_fits_its_ink_extent(point_size):
    """pygame.font's baseline is its ascent (the rise); no glyph's render is taller than the extent.

    Vera 24's '_' renders 29 pixels where the font states 28, so the extent is measured.
    """
    font = pygame.font.Font(bundled_font_path(font_name='Vera'), point_size)

    extent = ink_extent(font=cast('GameFont', font))

    assert extent.rise == font.get_ascent()
    for character in MEASURED_TEXT:
        assert font.size(character)[1] <= extent.height, character
    assert extent.height == max(font.size(character)[1] for character in MEASURED_TEXT)


def test_a_freetype_font_without_latin_glyphs_keeps_its_stated_heights():
    """With nothing to measure, the extent is the font's stated ascender and descender."""

    class NoLatinGlyphs(pygame.freetype.Font):
        """A real font reporting no glyph for any measured character."""

        def get_metrics(self, text, size=0):
            """Report every character missing.

            Returns:
                list[None]: No metrics, one per character.
            """
            return [None] * len(text)

    font = NoLatinGlyphs(bundled_font_path(font_name='Vera'), 14)

    extent = ink_extent(font=cast('GameFont', font))

    assert (extent.rise, extent.drop) == (font.get_sized_ascender(0), -font.get_sized_descender(0))


def test_line_height_is_the_ink_extents_height():
    """line_height is the extent's height for either kind."""
    for font in (
        pygame.freetype.Font(bundled_font_path(font_name='Vera'), 14),
        pygame.font.Font(bundled_font_path(font_name='Vera'), 14),
    ):
        game_font = cast('GameFont', font)
        assert line_height(font=game_font) == ink_extent(font=game_font).height


def test_ink_extent_refuses_a_font_of_neither_kind():
    """Anything else is a bug: refused, never a guessed height."""
    with pytest.raises(TypeError, match='line height'):
        ink_extent(font=cast('GameFont', object()))


CORE_NOTO_SANS_REGULAR_FILE_NAME = 'NotoSans-Regular.ttf'


class TestCatalogNames:
    """A catalog id loads the catalog's file in both font systems; it is never a system font."""

    @pytest.fixture
    def no_system_font_lookup(self, mocker):
        """Fail any test that asks pygame for a system font."""
        mocker.patch.object(
            pygame.freetype, 'SysFont', side_effect=AssertionError('freetype SysFont called')
        )
        mocker.patch.object(pygame.font, 'SysFont', side_effect=AssertionError('SysFont called'))

    def test_a_core_face_loads_its_file_in_both_font_systems(self, no_system_font_lookup):
        engine_path = resolve_font_file(font_name='noto-sans-regular', game_package=None)
        assert engine_path is not None

        freetype_font = FontManager.font({'font_name': 'noto-sans-regular', 'font_size': 18})
        pygame_font = FontManager.pygame_font({'font_name': 'noto-sans-regular', 'font_size': 18})

        assert Path(cast('pygame.freetype.Font', freetype_font).path) == engine_path
        assert isinstance(pygame_font, pygame.font.Font)
        assert pygame_font.render('Glitchy', antialias=True, color=(255, 255, 255)).get_width() > 0

    @pytest.mark.parametrize('font_name', ['Vera', 'vera'])
    def test_vera_loads_the_same_file_and_pixels_as_before(self, font_name, no_system_font_lookup):
        assert bundled_font_path(font_name=font_name) == DEFAULT_FONT_FILE
        loaded_font = cast(
            'pygame.font.Font',
            FontManager.pygame_font({'font_name': font_name, 'font_size': 20}),
        )
        reference = pygame.font.Font(DEFAULT_FONT_FILE, 20)
        white = (255, 255, 255)

        loaded_pixels = pygame.image.tobytes(
            loaded_font.render(SAMPLE_TEXT, antialias=True, color=white), 'RGBA'
        )
        reference_pixels = pygame.image.tobytes(
            reference.render(SAMPLE_TEXT, antialias=True, color=white), 'RGBA'
        )

        assert loaded_pixels == reference_pixels


STAND_IN_GAME_PACKAGE = 'standin_font_scope_game'


class FontRecordingScene(Scene):
    """A scene that records the file ``Vera`` resolves to in its ``setup()``."""

    font_path_in_setup: Path | None = None

    def setup(self) -> None:
        """Ask for the font, as a game making its fonts in ``setup()`` does."""
        self.font_path_in_setup = bundled_font_path(font_name='Vera')


def write_stand_in_game_package(*, folder: Path) -> type[FontRecordingScene]:
    """Write a stand-in game package (its catalog names ``vera`` as the bold file) in a folder.

    Its scene records the file ``Vera`` resolves to in its ``setup()``, as a game making its
    fonts there does.

    Returns:
        type[FontRecordingScene]: The game's scene class (module ``<package>.game``).
    """
    package_folder = folder / STAND_IN_GAME_PACKAGE
    (package_folder / 'fonts').mkdir(parents=True)
    (package_folder / '__init__.py').write_text('', encoding='utf-8')
    (package_folder / 'fonts' / 'catalog.toml').write_text(GAME_CATALOG_TEXT, encoding='utf-8')
    for file_name in ('VeraBd.ttf', 'COPYRIGHT.TXT'):
        (package_folder / 'fonts' / file_name).write_bytes(
            (BUNDLED_FONT_DIRECTORY / file_name).read_bytes()
        )
    return type(
        'StandInGameScene', (FontRecordingScene,), {'__module__': f'{STAND_IN_GAME_PACKAGE}.game'}
    )


def run_engine_of(*, game: type[Scene]) -> None:
    """Make the current engine context's engine a stand-in whose game is ``game``.

    Only the engine's ``game`` (the scene class GameEngine is given) is read by the font lookup.
    """
    stand_in_engine = cast('GameEngine', types.SimpleNamespace(game=game))
    current_context().value(slot=CURRENT_ENGINE_SLOT).engine = stand_in_engine


@contextlib.contextmanager
def stand_in_game_scene(*, folder: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Scene]:
    """Make a stand-in game and run its scene under a stand-in engine in a fresh engine context.

    The package is on ``sys.path`` (through ``monkeypatch``, undone as the block ends) and in
    ``sys.modules`` only inside the block.

    Yields:
        Scene: The game's scene, active in the context's scene manager.
    """
    scene_class = write_stand_in_game_package(folder=folder)
    try:
        with monkeypatch.context() as scoped_patch:
            scoped_patch.syspath_prepend(str(folder))
            with EngineContext(name='font-scope').active():
                run_engine_of(game=scene_class)
                manager = SceneManager()
                manager.active_scene = scene_class()
                yield manager.active_scene
    finally:
        sys.modules.pop(STAND_IN_GAME_PACKAGE, None)


class TestGamePackageScope:
    """The running engine's game picks the game's own catalog and keys the font cache."""

    @pytest.fixture
    def game_scene(self, tmp_path, monkeypatch):
        """A scene of a stand-in game whose catalog names ``vera`` as the bold file.

        Yields:
            Scene: The scene, active in a fresh engine context's scene manager.
        """
        with stand_in_game_scene(folder=tmp_path, monkeypatch=monkeypatch) as scene:
            yield scene

    def test_the_stand_in_game_leaves_nothing_behind(self, tmp_path, monkeypatch):
        path_before = list(sys.path)
        with stand_in_game_scene(folder=tmp_path, monkeypatch=monkeypatch):
            bundled_font_path(font_name='Vera')
            assert str(tmp_path) in sys.path
            assert STAND_IN_GAME_PACKAGE in sys.modules
        assert STAND_IN_GAME_PACKAGE not in sys.modules
        assert sys.path == path_before

    def test_a_font_asked_for_in_the_games_setup_uses_the_games_catalog(
        self, tmp_path, monkeypatch
    ):
        """SceneManager runs setup() before it makes the scene active: the engine's game answers."""
        scene_class = write_stand_in_game_package(folder=tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            with EngineContext(name='font-setup').active():
                run_engine_of(game=scene_class)
                scene = scene_class()
                SceneManager().switch_to_scene(scene)
                font_path = required(scene.font_path_in_setup, what='the setup font path')
        finally:
            sys.modules.pop(STAND_IN_GAME_PACKAGE, None)

        assert font_path.name == 'VeraBd.ttf'
        assert font_path.parent.parent.name == STAND_IN_GAME_PACKAGE

    @pytest.mark.usefixtures('game_scene')
    def test_the_games_catalog_wins_while_the_pause_scene_is_up(self):
        """The engine's own scenes (pause, game over, dialogs) use the running game's fonts."""
        scene_manager = SceneManager()
        scene_manager.active_scene = PauseScene()

        font_path = required(bundled_font_path(font_name='Vera'), what='the game file')

        assert font_path.name == 'VeraBd.ttf'
        assert font_path.parent.parent.name == STAND_IN_GAME_PACKAGE

    def test_a_caller_naming_its_catalog_package_reads_it_with_no_engine(
        self, tmp_path, monkeypatch
    ):
        """A game's own code names its catalog: a scene built with no engine running draws its face.

        Without ``game_package`` the name means the engine's Vera (no running game); with it, the
        stand-in game's catalog answers (its ``vera`` is the bold file), through both the path
        lookup and the font made from it.
        """
        write_stand_in_game_package(folder=tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            with EngineContext(name='caller-named-package').active():
                engine_file = bundled_font_path(font_name='Vera')
                game_file = required(
                    bundled_font_path(font_name='Vera', game_package=STAND_IN_GAME_PACKAGE),
                    what='the game file',
                )
                font = FontManager.text_font(
                    font_config={
                        'font_name': 'Vera',
                        'font_size': 16,
                        'game_package': STAND_IN_GAME_PACKAGE,
                    }
                )
                engine_font = FontManager.text_font(
                    font_config={'font_name': 'Vera', 'font_size': 16}
                )
        finally:
            sys.modules.pop(STAND_IN_GAME_PACKAGE, None)

        assert engine_file == DEFAULT_FONT_FILE
        assert game_file.name == 'VeraBd.ttf'
        assert game_file.parent.parent.name == STAND_IN_GAME_PACKAGE
        assert font_file_of(font=font) == game_file
        # Two fonts of two files: never one cached font for both
        assert font is not engine_font
        assert font_file_of(font=engine_font) == DEFAULT_FONT_FILE

    def test_a_caller_naming_its_catalog_package_wins_over_the_running_game(
        self, tmp_path, monkeypatch
    ):
        """The package the caller names is the one read, whatever game the engine runs."""
        write_stand_in_game_package(folder=tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            with EngineContext(name='caller-over-engine').active():
                run_engine_of(game=PauseScene)
                game_file = bundled_font_path(font_name='Vera', game_package=STAND_IN_GAME_PACKAGE)
        finally:
            sys.modules.pop(STAND_IN_GAME_PACKAGE, None)

        assert game_file is not None
        assert game_file.parent.parent.name == STAND_IN_GAME_PACKAGE

    def test_a_game_naming_its_catalog_package_is_scoped_to_that_package(self):
        """``Scene.FONT_CATALOG_PACKAGE``: lookups use the named package, not the class's own."""
        game_class = game_naming_screen_font(None)
        game_class.FONT_CATALOG_PACKAGE = 'some_catalog_package'
        with EngineContext(name='named-catalog-package').active():
            run_engine_of(game=game_class)

            assert current_game_package() == 'some_catalog_package'

    def test_a_game_in_the_engines_own_package_has_no_game_catalog(self):
        """The engine's catalog is never loaded a second time as a game's."""
        with EngineContext(name='engine-game').active():
            run_engine_of(game=PauseScene)
            assert current_game_package() is None
            assert bundled_font_path(font_name='Vera') == DEFAULT_FONT_FILE

    @pytest.mark.usefixtures('game_scene')
    def test_a_games_lookup_is_memoized_apart_from_no_game(self, mocker):
        bundled_font_path(font_name='Vera')
        spy = mocker.spy(font_manager_module, 'resolve_font')

        bundled_font_path(font_name='Vera')

        assert spy.call_count == 0
        with EngineContext(name='memo-no-game').active():
            assert bundled_font_path(font_name='Vera') == DEFAULT_FONT_FILE
        assert spy.call_count == 1

    def test_without_an_engine_the_engine_file_answers(self, tmp_path, monkeypatch):
        """A game's scene active with no engine running: no game, so the engine's catalog."""
        scene_class = write_stand_in_game_package(folder=tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            with EngineContext(name='no-engine').active():
                SceneManager().active_scene = scene_class()
                assert current_game_package() is None
                assert bundled_font_path(font_name='Vera') == DEFAULT_FONT_FILE
        finally:
            sys.modules.pop(STAND_IN_GAME_PACKAGE, None)

    @pytest.mark.usefixtures('game_scene')
    def test_the_games_catalog_wins_inside_its_scene(self):
        font_path = bundled_font_path(font_name='Vera')

        assert font_path is not None
        assert font_path.name == 'VeraBd.ttf'
        assert font_path.parent.name == 'fonts'

    @pytest.mark.usefixtures('game_scene')
    @pytest.mark.parametrize('entry_point', ['font', 'pygame_font', 'text_font'])
    def test_two_games_never_share_a_font_through_any_entry_point(self, entry_point):
        def load():
            font_config = {'font_name': 'Vera', 'font_size': 16}
            if entry_point == 'text_font':
                return FontManager.text_font(font_config=font_config).font
            return getattr(FontManager, entry_point)(font_config)

        def file_name_of(font):
            path = getattr(font, 'path', None)
            if path is not None:
                return Path(path).name
            # pygame.font.Font has no path: tell the files apart by the pixels they draw
            return font.render('Glitchy', antialias=True, color=(255, 255, 255)).get_size()

        inside = file_name_of(load())
        with EngineContext(name='other-game').active():
            outside = file_name_of(load())
        expected_outside = (
            file_name_of(pygame.font.Font(DEFAULT_FONT_FILE, 16))
            if (entry_point != 'font')
            else DEFAULT_FONT_FILE.name
        )

        assert inside != outside
        assert outside == expected_outside

    @pytest.mark.usefixtures('game_scene')
    @pytest.mark.parametrize('entry_point', ['font', 'pygame_font', 'text_font'])
    @pytest.mark.parametrize('game_first', [True, False], ids=['game-first', 'no-game-first'])
    def test_two_games_never_share_a_vera_fallback_through_any_entry_point(
        self, mocker, entry_point, game_first
    ):
        """A system font that cannot load draws with each game's own ``vera`` file.

        Gap: the two-games test above asks only names a catalog resolves, never one that takes
        the fallback, whose font was cached under a settings-only key: the game that asked
        first decided the file every other game was served.
        """
        mocker.patch.object(pygame.freetype, 'SysFont', side_effect=FileNotFoundError('no font'))
        mocker.patch.object(pygame.font, 'SysFont', side_effect=FileNotFoundError('no font'))
        game_vera = required(bundled_font_path(font_name='vera'), what='the game vera file')

        def drawn_file() -> Path | None:
            font_config = {'font_name': 'NoSuchFace', 'font_size': 16}
            if entry_point == 'text_font':
                return font_file_of(font=FontManager.text_font(font_config=font_config))
            if entry_point == 'font':
                return font_file_of(font=FontManager.font(font_config))
            return font_file_of(font=FontManager.pygame_font(font_config))

        def drawn_file_outside() -> Path | None:
            with EngineContext(name='other-game').active():
                return drawn_file()

        if game_first:
            inside, outside = drawn_file(), drawn_file_outside()
        else:
            outside = drawn_file_outside()
            inside = drawn_file()

        assert inside == game_vera
        assert outside == DEFAULT_FONT_FILE

    @pytest.mark.usefixtures('game_scene')
    @pytest.mark.parametrize('game_first', [True, False], ids=['game-first', 'no-game-first'])
    def test_a_freetype_failure_drawn_with_pygame_is_keyed_on_each_games_file(
        self, mocker, game_first
    ):
        """Under --font-system freetype, a freetype font raising OSError is drawn by pygame.font.

        get_font's fallback: the TextFont then draws with the pygame.font font, whose system
        font also failed, so it is this game's ``vera``. Keyed on the file the freetype path
        expected (none: a system name), every game would get the first game's TextFont.
        """
        mocker.patch.object(pygame.freetype, 'SysFont', side_effect=OSError('unreadable font'))
        mocker.patch.object(pygame.font, 'SysFont', side_effect=FileNotFoundError('no font'))
        game_vera = required(bundled_font_path(font_name='vera'), what='the game vera file')

        def drawn_file() -> Path | None:
            FontManager.set_font_system(font_system='freetype')
            font_config = {'font_name': 'NoSuchFace', 'font_size': 16}
            return font_file_of(font=FontManager.text_font(font_config=font_config))

        def drawn_file_outside() -> Path | None:
            with EngineContext(name='other-game').active():
                return drawn_file()

        if game_first:
            inside, outside = drawn_file(), drawn_file_outside()
        else:
            outside = drawn_file_outside()
            inside = drawn_file()

        assert inside == game_vera
        assert outside == DEFAULT_FONT_FILE

    @pytest.mark.usefixtures('game_scene')
    def test_every_cached_font_is_keyed_on_the_file_it_was_made_from(self, mocker):
        """The class invariant: no process-wide font is reachable from a game of another file.

        Two games whose catalogs give ``vera`` different files ask every entry point in every
        font system, for a catalog name and for a system font that cannot load (the Vera
        fallback). Every cache entry's key must end with the file its font draws from, so a
        lookup (which builds the key from its own game's file) can only reach its own game's
        fonts. Only a system font pygame found by name may go unkeyed; none loads here.
        """
        mocker.patch.object(pygame.freetype, 'SysFont', side_effect=FileNotFoundError('no font'))
        mocker.patch.object(pygame.font, 'SysFont', side_effect=TypeError('no font'))

        def ask_every_entry_point() -> None:
            for font_name in ('Vera', 'NoSuchFace'):
                font_config = {'font_name': font_name, 'font_size': 15}
                FontManager.font(font_config)
                FontManager.pygame_font(font_config)
                for font_system in ('auto', 'pygame', 'freetype'):
                    FontManager.set_font_system(font_system=font_system)
                    FontManager.text_font(font_config=font_config)

        ask_every_entry_point()
        with EngineContext(name='other-game').active():
            ask_every_entry_point()

        drawn_files = {
            key: font_file_of(font=cast('GameFont | TextFont', font))
            for key, font in FontManager._font_cache.items()
        }
        assert len(drawn_files) == 20
        assert {path.name for path in drawn_files.values() if path is not None} == {
            'Vera.ttf',
            'VeraBd.ttf',
        }
        assert all(
            path is not None and key.endswith(f'@{path}') for key, path in drawn_files.items()
        )

    @pytest.mark.usefixtures('game_scene')
    def test_every_key_from_a_resolved_file_contains_that_files_path(self):
        FontManager.font({'font_name': 'Vera', 'font_size': 16})
        FontManager.pygame_font({'font_name': 'Vera', 'font_size': 16})
        FontManager.text_font(font_config={'font_name': 'Vera', 'font_size': 16})
        game_file = required(bundled_font_path(font_name='Vera'), what='the game file')

        assert len(FontManager._font_cache) >= 3
        assert all(str(game_file) in key for key in FontManager._font_cache)


class TestResolvedPathMemo:
    """A name resolves once per engine context and game package; later lookups read the memo."""

    def test_a_second_lookup_in_the_same_context_does_not_resolve_again(self, mocker):
        spy = mocker.spy(font_manager_module, 'resolve_font')

        first = bundled_font_path(font_name='Vera')
        second = bundled_font_path(font_name='vera')
        unknown_first = bundled_font_path(font_name='no-such-font')
        unknown_second = bundled_font_path(font_name='no-such-font')

        assert first == second == DEFAULT_FONT_FILE
        assert unknown_first is None
        assert unknown_second is None
        assert spy.call_count == 2

    def test_another_context_resolves_on_its_own(self, mocker):
        bundled_font_path(font_name='Vera')
        spy = mocker.spy(font_manager_module, 'resolve_font')

        with EngineContext(name='memo-other').active():
            bundled_font_path(font_name='Vera')

        assert spy.call_count == 1


ENGINE_FONTS_FOLDER = ENGINE_CATALOG_PATH.parent


def engine_catalog_with_corrupt_file(*, folder: Path, corrupt_file: str) -> FontCatalog:
    """Copy the engine catalog with Vera and Noto Sans, one bundled file's first byte flipped.

    Args:
        folder: Where the copy is made.
        corrupt_file: The corrupted file's path relative to the catalog's folder.

    Returns:
        FontCatalog: The copy, loaded (its other faces' files are not copied).
    """
    shutil.copy(ENGINE_CATALOG_PATH, folder / ENGINE_CATALOG_PATH.name)
    for data_folder in ('bitstream_vera', 'core/noto-sans'):
        shutil.copytree(ENGINE_FONTS_FOLDER / data_folder, folder / data_folder)
    corrupted = folder / corrupt_file
    content = bytearray(corrupted.read_bytes())
    content[0] ^= 0xFF
    corrupted.write_bytes(bytes(content))
    return load_catalog(path=folder / ENGINE_CATALOG_PATH.name)


def pygame_pixels(font: pygame.font.Font) -> bytes:
    """Render SAMPLE_TEXT in white with a pygame.font font.

    Returns:
        bytes: The render's RGBA bytes.
    """
    return pygame.image.tobytes(font.render(SAMPLE_TEXT, antialias=True, color=WHITE), 'RGBA')


WHITE = (255, 255, 255)


class TestABrokenEngineFont:
    """A corrupt or missing engine font logs one ERROR and draws with Vera: the game still runs."""

    @pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'noto-sans-regular'", count=1)
    def test_a_corrupt_core_face_draws_with_vera(self, tmp_path, mocker):
        catalog = engine_catalog_with_corrupt_file(
            folder=tmp_path, corrupt_file='core/noto-sans/NotoSans-Regular.ttf'
        )
        mocker.patch.object(resolver_module, 'engine_catalog', return_value=catalog)
        vera_copy = tmp_path / 'bitstream_vera' / 'Vera.ttf'

        with EngineContext(name='corrupt-noto').active():
            FontManager.OPTIONS['font_name'] = 'noto-sans-regular'
            freetype_font = cast(
                'pygame.freetype.Font',
                FontManager.font({'font_name': 'noto-sans-regular', 'font_size': 14}),
            )
            line = bundled_font(bold=False, size=14)

            assert Path(freetype_font.path) == vera_copy
            assert pygame_pixels(cast('pygame.font.Font', line.font)) == pygame_pixels(
                pygame.font.Font(vera_copy, 14)
            )

    @pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'noto-sans-regular'", count=1)
    def test_a_failed_font_is_not_read_again(self, tmp_path, mocker):
        catalog = engine_catalog_with_corrupt_file(
            folder=tmp_path, corrupt_file='core/noto-sans/NotoSans-Regular.ttf'
        )
        mocker.patch.object(resolver_module, 'engine_catalog', return_value=catalog)
        spy = mocker.spy(font_manager_module, 'resolve_font')

        with EngineContext(name='corrupt-noto-memo').active():
            for size in (14, 20):
                FontManager.pygame_font({'font_name': 'noto-sans-regular', 'font_size': size})
                FontManager.font({'font_name': 'noto-sans-regular', 'font_size': size})

        asked_names = [call.kwargs['font_name'] for call in spy.call_args_list]
        assert asked_names.count('noto-sans-regular') == 1

    @pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'vera'", count=1)
    def test_a_corrupt_vera_draws_with_pygames_default_font(self, tmp_path, mocker):
        catalog = engine_catalog_with_corrupt_file(
            folder=tmp_path, corrupt_file='bitstream_vera/Vera.ttf'
        )
        mocker.patch.object(resolver_module, 'engine_catalog', return_value=catalog)
        pygame_default_file = Path(pygame.__file__).parent / pygame.font.get_default_font()

        with EngineContext(name='corrupt-vera').active():
            freetype_font = cast('pygame.freetype.Font', FontManager.font())
            line = bundled_font(bold=False, size=14)

            assert Path(freetype_font.path) == pygame_default_file
            assert pygame_pixels(cast('pygame.font.Font', line.font)) == pygame_pixels(
                pygame.font.Font(pygame_default_file, 14)
            )

    @pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'noto-sans-regular'", count=1)
    @pytest.mark.expected_log('ERROR', 'game.fonts', "Engine font 'vera'", count=1)
    def test_a_missing_core_face_and_a_corrupt_vera_still_draw_text(self, tmp_path, mocker):
        catalog = engine_catalog_with_corrupt_file(
            folder=tmp_path, corrupt_file='bitstream_vera/Vera.ttf'
        )
        (tmp_path / 'core' / 'noto-sans' / 'NotoSans-Regular.ttf').unlink()
        mocker.patch.object(resolver_module, 'engine_catalog', return_value=catalog)

        with EngineContext(name='missing-noto').active():
            default_line = bundled_font(bold=False, size=14)
            FontManager.OPTIONS['font_name'] = 'noto-sans-regular'
            noto_line = bundled_font(bold=False, size=14)

            assert default_line.render(SAMPLE_TEXT).get_bounding_rect().width > 0
            assert noto_line.render(SAMPLE_TEXT).get_bounding_rect().width > 0


def engine_catalog_without_press_start_2p_on_disk() -> FontCatalog:
    """The engine catalog with Press Start 2P downloadable only (Task 16's shape), never cached.

    Returns:
        FontCatalog: The changed catalog (every other face as it is).
    """
    catalog = load_catalog(path=ENGINE_CATALOG_PATH)
    press_start = required(catalog.entry(font_id='press-start-2p-regular'), what='Press Start 2P')
    remote_file = press_start.files[0].model_copy(
        update={
            'sources': (
                FontsourceSource(
                    kind='fontsource',
                    font_id='press-start-2p',
                    version='5.2.5',
                    subset='latin',
                    weight=400,
                    style='normal',
                ),
            )
        }
    )
    downloadable = press_start.model_copy(update={'files': (remote_file,)})
    return catalog.model_copy(
        update={
            'fonts': tuple(
                downloadable if entry.id == downloadable.id else entry for entry in catalog.fonts
            )
        }
    )


UNREADABLE_CATALOG_GAME_PACKAGE = 'standin_unreadable_catalog_game'
# A name only the game's catalog would hold, were it readable
UNREADABLE_CATALOG_GAME_FACE_ID = 'standin-game-only'


CORRUPT_GAME_PACKAGE = 'standin_corrupt_face_game'
CORRUPT_GAME_FACE_ID = 'standin-corrupt'


class TestACatalogNameWithNoFile:
    """A catalog name whose face is not on disk is drawn by the fallback chain, never pygame's."""

    @pytest.mark.expected_log(
        'WARNING', 'game.fonts', "Font 'press-start-2p-regular' is unavailable", count=1
    )
    def test_it_draws_with_the_chains_face_in_both_font_systems(self, mocker, monkeypatch, caplog):
        # Not on disk: no bundled file, and no disk cache to hold a copy (the tests' filled
        # cache holds one: tests/filled_font_cache.py)
        monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, '')
        mocker.patch.object(
            resolver_module,
            'engine_catalog',
            return_value=engine_catalog_without_press_start_2p_on_disk(),
        )
        mocker.patch.object(pygame.font, 'SysFont', side_effect=AssertionError('SysFont called'))
        mocker.patch.object(
            pygame.freetype, 'SysFont', side_effect=AssertionError('freetype SysFont called')
        )
        noto_file = ENGINE_FONTS_FOLDER / 'core' / 'noto-sans' / CORE_NOTO_SANS_REGULAR_FILE_NAME

        with EngineContext(name='press-start-not-on-disk').active():
            path = bundled_font_path(font_name='Press-Start-2P-Regular')
            freetype_font = cast(
                'pygame.freetype.Font',
                FontManager.font({'font_name': 'press-start-2p-regular', 'font_size': 16}),
            )
            pygame_font = cast(
                'pygame.font.Font',
                FontManager.pygame_font({'font_name': 'press-start-2p-regular', 'font_size': 16}),
            )

        assert path == noto_file
        assert Path(freetype_font.path) == noto_file
        assert pygame_pixels(pygame_font) == pygame_pixels(pygame.font.Font(noto_file, 16))
        # The one WARNING says why the face is missing (the resolver's reason, review M3)
        (warning,) = [
            record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING
        ]
        assert 'not on disk' in warning

    def test_a_name_in_no_catalog_is_still_a_system_font(self):
        with EngineContext(name='system-font-name').active():
            assert bundled_font_path(font_name=FAKE_SYSTEM_FONT_NAME) is None

    @pytest.mark.expected_log('WARNING', 'game.fonts', f"Font '{CORRUPT_GAME_FACE_ID}'", count=1)
    def test_a_corrupt_game_face_with_no_engine_face_of_its_id_gets_one_true_warning(
        self, tmp_path, monkeypatch, caplog
    ):
        """Planned by the loader, then drawn: one WARNING, naming the damage and the face drawn.

        Nothing claims the engine's face of that id draws it: the engine has none.
        """
        game = write_game_with_a_corrupt_face(folder=tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            with (
                EngineContext(name='corrupt-game-face').active(),
                caplog.at_level(logging.INFO, logger='game.fonts'),
            ):
                run_engine_of(game=game)
                planned = missing_fonts(
                    font_ids=(CORRUPT_GAME_FACE_ID,), game_package=CORRUPT_GAME_PACKAGE
                )
                drawn_with = bundled_font_path(font_name=CORRUPT_GAME_FACE_ID)
        finally:
            sys.modules.pop(CORRUPT_GAME_PACKAGE, None)

        assert planned == ()
        assert drawn_with is not None
        assert drawn_with.read_bytes() != (tmp_path / 'Corrupt.ttf').read_bytes()
        (warning,) = [
            record.getMessage()
            for record in caplog.records
            if record.levelno >= logging.WARNING and CORRUPT_GAME_FACE_ID in record.getMessage()
        ]
        assert 'SHA-256' in warning
        assert 'drawn with' in warning
        assert 'engine font of that name' not in warning

    @pytest.mark.expected_log(
        'WARNING', 'game.fonts', f'{UNREADABLE_CATALOG_GAME_PACKAGE}/fonts/catalog.toml', count=1
    )
    def test_an_undeclared_game_only_name_with_an_unreadable_catalog_leads_to_its_one_warning(
        self, tmp_path, monkeypatch, caplog
    ):
        """No silent path: the game's own name, never declared, is drawn after the catalog's line.

        The catalog cannot be read, so no catalog holds the name and it is drawn as a system font;
        the engine's names it draws are noted at INFO, never warned about one by one.
        """
        game = write_game_with_an_unreadable_catalog(folder=tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            with (
                EngineContext(name='unreadable-game-catalog').active(),
                caplog.at_level(logging.INFO, logger='game.fonts'),
            ):
                run_engine_of(game=game)
                game_only = bundled_font_path(font_name=UNREADABLE_CATALOG_GAME_FACE_ID)
                vera = bundled_font_path(font_name='vera')
        finally:
            sys.modules.pop(UNREADABLE_CATALOG_GAME_PACKAGE, None)

        assert game_only is None
        assert vera == resolve_font_file(font_name='vera', game_package=None)
        (warning,) = [record for record in caplog.records if record.levelno >= logging.WARNING]
        assert 'cannot be read' in warning.getMessage()


def write_game_with_a_corrupt_face(*, folder: Path) -> type[Scene]:
    """Write a stand-in game whose catalog's one face (an id the engine lacks) is altered.

    Returns:
        The game's scene class (module ``<package>.game``).
    """
    fonts_folder = folder / CORRUPT_GAME_PACKAGE / 'fonts'
    fonts_folder.mkdir(parents=True)
    (fonts_folder.parent / '__init__.py').write_text('', encoding='utf-8')
    catalog_text = GAME_CATALOG_TEXT.replace('id = "vera"', f'id = "{CORRUPT_GAME_FACE_ID}"')
    (fonts_folder / 'catalog.toml').write_text(catalog_text, encoding='utf-8')
    (fonts_folder / 'COPYRIGHT.TXT').write_bytes(
        (BUNDLED_FONT_DIRECTORY / 'COPYRIGHT.TXT').read_bytes()
    )
    altered = bytearray((BUNDLED_FONT_DIRECTORY / 'VeraBd.ttf').read_bytes())
    altered[0] ^= 0xFF
    (fonts_folder / 'VeraBd.ttf').write_bytes(bytes(altered))
    (folder / 'Corrupt.ttf').write_bytes(bytes(altered))
    return type('CorruptFaceGame', (Scene,), {'__module__': f'{CORRUPT_GAME_PACKAGE}.game'})


def write_game_with_an_unreadable_catalog(*, folder: Path) -> type[Scene]:
    """Write a stand-in game whose font catalog is not valid TOML.

    Returns:
        The game's scene class (module ``<package>.game``).
    """
    fonts_folder = folder / UNREADABLE_CATALOG_GAME_PACKAGE / 'fonts'
    fonts_folder.mkdir(parents=True)
    (fonts_folder.parent / '__init__.py').write_text('', encoding='utf-8')
    catalog_text = GAME_CATALOG_TEXT.replace(
        'id = "vera"', f'id = "{UNREADABLE_CATALOG_GAME_FACE_ID}"'
    )
    (fonts_folder / 'catalog.toml').write_text(
        catalog_text + '\nthis is = = not toml\n', encoding='utf-8'
    )
    return type(
        'UnreadableCatalogGame', (Scene,), {'__module__': f'{UNREADABLE_CATALOG_GAME_PACKAGE}.game'}
    )


ARABIC_WORD = 'سلام'
# A name in a sentence: drawn whole by the shaping path, left to right
MIXED_LINE = 'Hi سلام'
SHAPED_POINT_SIZE = 32


def _arabic_font_path() -> Path:
    """Return the fixture Arabic face's file (a script subset: no Latin glyphs)."""
    return fixture_font_path(font_id='noto-sans-arabic-regular')


def _text_font_in_mode(*, font_system: str, font_path: Path, mocker) -> TextFont:
    """Wrap a file's fonts as FontManager.text_font does under each --font-system."""
    pygame_font = font_manager_pygame_font(
        mocker=mocker, font_path=font_path, size=SHAPED_POINT_SIZE
    )
    if font_system == 'freetype':
        return TextFont(
            font=cast('GameFont', pygame.freetype.Font(font_path, SHAPED_POINT_SIZE)),
            metrics_font=pygame_font,
        )
    return TextFont(font=cast('GameFont', pygame_font), padded=font_system == 'pygame')


def _shaped(*, font_path: Path | None, text: str) -> pygame.Surface:
    """Return what the shaping helper draws for a line of the file at SHAPED_POINT_SIZE."""
    return render_shaped_line(
        font_file=font_path,
        point_size=SHAPED_POINT_SIZE,
        text=text,
        color=WHITE,
        antialias=FontManager.antialias(),
    ).surface


class NotAFont:
    """A declared test double: an object that is no pygame.font, freetype or TextFont font."""


class TestTheFontsFileAndSize:
    """font_file_of and font_point_size_of: what the shaping helper is given for a font."""

    def test_a_freetype_font_gives_its_path(self):
        font_path = _arabic_font_path()
        assert font_file_of(font=pygame.freetype.Font(font_path, 20)) == font_path

    def test_a_pygame_font_made_by_font_manager_gives_the_file_resolved_for_its_name(self):
        font = FontManager.pygame_font(font_config={'font_name': 'Vera', 'font_size': 14})
        assert font_file_of(font=font) == bundled_font_path(font_name='Vera')

    def test_the_vera_fallback_for_a_missing_system_font_gives_veras_file(self, mocker):
        mocker.patch.object(pygame.font, 'SysFont', side_effect=FileNotFoundError)
        font = FontManager.pygame_font(font_config={'font_name': 'NoSuchFace', 'font_size': 14})
        assert font_file_of(font=font) == bundled_font_path(font_name='vera')

    def test_a_pygame_font_of_no_known_file_gives_none(self):
        assert font_file_of(font=cast('GameFont', pygame.font.Font(None, 14))) is None

    def test_a_font_of_an_unknown_type_gives_no_file(self):
        assert font_file_of(font=cast('GameFont', NotAFont())) is None

    def test_a_font_of_an_unknown_type_has_no_point_size(self):
        with pytest.raises(TypeError, match='NotAFont'):
            font_point_size_of(font=cast('GameFont', NotAFont()))

    @pytest.mark.parametrize('font_system', ['auto', 'pygame', 'freetype'])
    def test_a_text_font_gives_its_fonts_file_and_size(self, font_system, mocker):
        font_path = _arabic_font_path()
        font = _text_font_in_mode(font_system=font_system, font_path=font_path, mocker=mocker)
        assert font_file_of(font=font) == font_path
        assert font_point_size_of(font=font) == SHAPED_POINT_SIZE

    @pytest.mark.parametrize(
        ('size', 'resolution', 'expected'),
        [(20, 72, 20), (20.4, 72, 20), ((10, 20), 72, 20), (20, 144, 40)],
    )
    def test_a_freetype_size_becomes_whole_points_at_its_resolution(
        self, size, resolution, expected
    ):
        """A float rounds, a (width, height) size gives its height, the resolution scales it."""
        font = pygame.freetype.Font(_arabic_font_path(), size, resolution=resolution)
        assert font_point_size_of(font=font) == expected

    def test_a_pygame_font_gives_its_point_size(self):
        font = pygame.font.Font(_arabic_font_path(), 18)
        assert font_point_size_of(font=font) == font.point_size


class TestTextFontAsksTheShapingHelperFirst:
    """A TextFont line (and so render_line) that needs shaping is the shaping helper's render."""

    @pytest.mark.parametrize('text', [ARABIC_WORD, MIXED_LINE])
    def test_a_line_that_needs_shaping_is_drawn_by_the_shaping_helper(self, mocker, text):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font_path = _arabic_font_path()
        font = _text_font_in_mode(font_system='auto', font_path=font_path, mocker=mocker)

        drawn = render_line(font=font, text=text, color=WHITE)

        expected = _shaped(font_path=font_path, text=text)
        assert drawn.get_size() == expected.get_size()
        assert surface_pixels(surface=drawn) == surface_pixels(surface=expected)

    @pytest.mark.parametrize('font_system', ['pygame', 'freetype'])
    def test_every_font_system_draws_the_shaped_ink(self, mocker, font_system):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font_path = _arabic_font_path()
        font = _text_font_in_mode(font_system=font_system, font_path=font_path, mocker=mocker)

        drawn = render_line(font=font, text=ARABIC_WORD, color=WHITE)

        expected = _shaped(font_path=font_path, text=ARABIC_WORD)
        assert ink_pixels(surface=drawn) == ink_pixels(surface=expected)
        # The shaped line's top (so its baseline, at pygame.font's ascent) is the line's top
        assert drawn.get_bounding_rect().y == expected.get_bounding_rect().y

    def test_without_shaping_arabic_draws_through_the_fonts_own_render(self, mocker):
        patch_shaping_capabilities(mocker=mocker, shapes_text=False)
        font_path = _arabic_font_path()
        font = _text_font_in_mode(font_system='auto', font_path=font_path, mocker=mocker)

        drawn = render_line(font=font, text=ARABIC_WORD, color=WHITE)

        own_render = pygame.font.Font(font_path, SHAPED_POINT_SIZE).render(
            ARABIC_WORD, FontManager.antialias(), WHITE
        )
        assert surface_pixels(surface=drawn) == surface_pixels(surface=own_render)
        assert ink_pixels(surface=drawn) != ink_pixels(
            surface=_shaped(font_path=font_path, text=ARABIC_WORD)
        )

    @pytest.mark.parametrize('font_system', ['auto', 'pygame', 'freetype'])
    def test_a_latin_line_is_drawn_as_before(self, mocker, font_system):
        """Latin never reaches the shaping helper and its pixels are the site's own render."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font_path = required(bundled_font_path(font_name='Vera'), what='Vera')
        font = _text_font_in_mode(font_system=font_system, font_path=font_path, mocker=mocker)
        shaping_render = mocker.spy(font_manager_module, 'render_shaped_line')

        drawn = render_line(font=font, text=SAMPLE_TEXT, color=WHITE)
        mocker.patch.object(font_manager_module, 'needs_shaping', return_value=False)
        before = render_line(font=font, text=SAMPLE_TEXT, color=WHITE)

        assert shaping_render.call_count == 0
        assert surface_pixels(surface=drawn) == surface_pixels(surface=before)


class TestRenderLabelAsksTheShapingHelperFirst:
    """render_label (the Bitmappy film strip's labels, TextSprite's lines) shapes too."""

    @pytest.mark.parametrize('text', [ARABIC_WORD, MIXED_LINE])
    @pytest.mark.parametrize('font_kind', ['freetype', 'pygame'])
    def test_a_label_that_needs_shaping_draws_the_shaped_ink(self, mocker, text, font_kind):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font_path = _arabic_font_path()
        font = cast(
            'GameFont',
            pygame.freetype.Font(font_path, SHAPED_POINT_SIZE)
            if font_kind == 'freetype'
            else font_manager_pygame_font(
                mocker=mocker, font_path=font_path, size=SHAPED_POINT_SIZE
            ),
        )

        label = render_label(font=font, text=text, color=WHITE)

        assert ink_pixels(surface=label) == ink_pixels(
            surface=_shaped(font_path=font_path, text=text)
        )

    def test_a_freetype_label_puts_the_shaped_baseline_on_the_fonts_ascender(self, mocker):
        """A shaped label's ink sits where freetype's own label puts the same glyph.

        An isolated alef is one glyph shaped or not, so the shaped label (pygame.font's
        render on the freetype line box) and freetype's own label must ink the same rows and
        have the same size: measured pixels, not the implementation's placement formula.
        """
        alef = '\u0627'
        font_path = _arabic_font_path()
        font = cast('GameFont', pygame.freetype.Font(font_path, SHAPED_POINT_SIZE))
        patch_shaping_capabilities(mocker=mocker, shapes_text=False)
        own_label = render_label(font=font, text=alef, color=WHITE)
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)

        shaped_label = render_label(font=font, text=alef, color=WHITE)

        assert shaped_label.get_height() == own_label.get_height()
        assert shaped_label.get_bounding_rect().y == own_label.get_bounding_rect().y
        assert shaped_label.get_bounding_rect().height == own_label.get_bounding_rect().height

    def test_without_shaping_a_label_draws_through_its_own_render(self, mocker):
        patch_shaping_capabilities(mocker=mocker, shapes_text=False)
        font_path = _arabic_font_path()
        font = cast('GameFont', pygame.freetype.Font(font_path, SHAPED_POINT_SIZE))

        label = render_label(font=font, text=ARABIC_WORD, color=WHITE)

        assert label.get_bounding_rect().width > 0
        assert ink_pixels(surface=label) != ink_pixels(
            surface=_shaped(font_path=font_path, text=ARABIC_WORD)
        )


def game_naming_screen_font(screen_font: str | None) -> type[Scene]:
    """Return a stand-in game class naming this ``SCREEN_FONT`` (None: naming none).

    Returns:
        The class.
    """

    class ScreenFontGame(Scene):
        SCREEN_FONT = screen_font

    return ScreenFontGame


class TestTheGamesScreenFont:
    """The engine's own screens draw in the font the running game names (``Scene.SCREEN_FONT``)."""

    @pytest.mark.parametrize(('bold', 'size'), [(True, 45), (True, 14), (False, 30)])
    def test_a_game_naming_none_gets_the_engines_font(self, bold, size):
        """None, the default: exactly the engine's bundled font, so such a game draws as before."""
        with EngineContext(name='screen-font-none').active():
            run_engine_of(game=game_naming_screen_font(None))

            assert screen_font(bold=bold, size=size) is bundled_font(
                bold=bold, size=size, relative=True
            )

    def test_without_an_engine_the_engines_font_answers(self):
        with EngineContext(name='screen-font-no-engine').active():
            assert screen_font(bold=True, size=45) is bundled_font(
                bold=True, size=45, relative=True
            )

    @pytest.mark.parametrize(
        ('size', 'drawn_size'),
        [
            # On the grid: kept
            (8, 8),
            (16, 16),
            (40, 40),
            # Below the half-way point: down to the multiple under it
            (17, 16),
            (19, 16),
            (43, 40),
            # Past half-way: up to the multiple over it
            (14, 16),
            (21, 24),
            (30, 32),
            (45, 48),
            # Exactly half-way: up
            (12, 16),
            (20, 24),
            (44, 48),
            # Never under one cell
            (1, 8),
            (3, 8),
            (4, 8),
            (5, 8),
        ],
    )
    def test_a_pixel_face_is_drawn_at_the_nearest_multiple_of_its_grid(self, size, drawn_size):
        """The size asked is rounded to the grid's nearest multiple, ties up, never under one cell.

        The owner's ruling (2026-12-07): rounding down only ever shrinks the screens' text, and a
        small-capped pixel face at 8 is unreadable; the nearest multiple keeps every glyph on whole
        pixels at the size the screen meant. Never emboldened either.
        """
        with EngineContext(name='screen-font-pixel').active():
            run_engine_of(game=game_naming_screen_font('press-start-2p-regular'))

            font = screen_font(bold=True, size=size)

            # The face's own configuration at that size, with no bold asked of it
            assert font is FontManager.text_font(
                font_config={'font_name': 'press-start-2p-regular', 'font_size': drawn_size}
            )
            assert font.point_size == drawn_size
            drawn_file = font_file_of(font=font)
            assert drawn_file is not None
            assert drawn_file.name == 'PressStart2P-Regular.ttf'

    def test_a_face_without_a_grid_keeps_the_size_asked(self):
        with EngineContext(name='screen-font-readable').active():
            run_engine_of(game=game_naming_screen_font('noto-sans-regular'))

            font = screen_font(bold=True, size=45)

            assert font is FontManager.text_font(
                font_config={'font_name': 'noto-sans-regular', 'font_size': 45}
            )
            assert font.point_size == 45

    @pytest.mark.usefixtures('display_for_sprites')
    def test_the_pause_message_of_a_game_naming_none_is_vera_bold(self):
        """The pause screen's PAUSED, for a game naming no screen font: bold Vera at 45."""
        with EngineContext(name='screen-font-pause').active():
            run_engine_of(game=game_naming_screen_font(None))
            backdrop = pygame.Surface((320, 240))
            backdrop.fill((0, 0, 0))

            drawn = MessageScreen()._message()

            expected = render_line(
                font=bundled_font(bold=True, size=45, relative=True),
                text='PAUSED',
                color=(255, 255, 255),
            )
            assert rendered_bytes(drawn) == rendered_bytes(expected)
            vera_bold = font_file_of(font=bundled_font(bold=True, size=45, relative=True))
            assert vera_bold is not None
            assert vera_bold.name == 'VeraBd.ttf'

    @pytest.mark.usefixtures('display_for_sprites')
    def test_the_game_over_lines_of_a_game_naming_a_pixel_face_are_drawn_in_it(self):
        """A game-over line at 30, for a game naming Press Start 2P: that face at 32."""
        with EngineContext(name='screen-font-game-over').active():
            run_engine_of(game=game_naming_screen_font('press-start-2p-regular'))

            line = CenteredLineSprite('GAME OVER', (160, 120), color=(255, 0, 0), font_size=30)

            press_start = FontManager.text_font(
                font_config={'font_name': 'press-start-2p-regular', 'font_size': 32}
            )
            expected = render_line(font=press_start, text='GAME OVER', color=(255, 0, 0))
            assert rendered_bytes(line.image) == rendered_bytes(expected)
            assert line.image.get_size() == (9 * 32, 32)

    @pytest.mark.parametrize(
        ('font_id', 'grid'),
        [
            ('press-start-2p-regular', 8),
            ('PRESS-START-2P-REGULAR', 8),
            ('vera', None),
            ('nope', None),
        ],
    )
    def test_a_faces_grid_is_the_catalogs(self, font_id, grid):
        """A pixel face's grid, any case; None for a face without one or an id no catalog holds."""
        with EngineContext(name='screen-font-grid').active():
            assert face_grid(font_id=font_id) == grid
