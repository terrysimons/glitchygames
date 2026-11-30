"""The shared pause-style message screen (glitchygames/ui/message_screen.py).

Kept out of tests/scenes: tests there run with pygame's drawing mocked (tests/harness.py), and
these compare real pixels.
"""

from __future__ import annotations

import pygame
import pytest

from glitchygames.color import WHITE
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import bundled_font, bundled_font_path
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseOverlay
from glitchygames.ui.message_screen import MessageScreen

SCREEN_SIZE = (320, 240)
# The size of the PAUSED text in bold Vera: as wide as the default font's 72 was
PAUSE_MESSAGE_FONT_SIZE = 45


@pytest.fixture
def screenshot() -> pygame.Surface:
    """A game picture with some detail for the dimming to change.

    Returns:
        The surface.

    """
    pygame.init()
    surface = pygame.Surface(SCREEN_SIZE)
    surface.fill((40, 120, 200))
    pygame.draw.rect(surface, (250, 200, 10), pygame.Rect(20, 30, 100, 60))
    return surface


def pause_screen_as_before(
    *, screenshot: pygame.Surface, screen_size: tuple[int, int], antialias: bool = True
) -> bytes:
    """Draw the pause screen with the code PauseOverlay had before MessageScreen existed.

    Args:
        screenshot: The game picture under the screen.
        screen_size: The screen's (width, height).
        antialias: Whether the text is antialiased (the engine's --font-antialias).

    Returns:
        The picture's pixels.

    """
    overlay = pygame.Surface(screen_size)
    overlay.fill((0, 0, 0))
    overlay.set_alpha(128)
    # The message is the engine's bold Vera (it was pygame's default font), sized relative
    # to --font-size
    # pygame.font's own font: the reference the engine's text must reproduce byte for byte
    font = pygame.font.Font(bundled_font_path(font_name='VeraBd'), PAUSE_MESSAGE_FONT_SIZE)
    text_surface = font.render('PAUSED', antialias=antialias, color=WHITE)
    text_rect = text_surface.get_rect()
    text_rect.center = (screen_size[0] // 2, screen_size[1] // 2)
    image = screenshot.copy()
    image.blit(overlay, (0, 0))
    image.blit(text_surface, text_rect)
    return pygame.image.tobytes(image, 'RGB')


def test_the_pause_screen_renders_as_before(screenshot):
    """PauseOverlay's picture is pixel for pixel what it drew before the shared screen."""
    game = Scene(options={})
    game.screen_width, game.screen_height = SCREEN_SIZE  # the picture's own size
    overlay = PauseOverlay(game, screenshot)
    assert pygame.image.tobytes(overlay.image, 'RGB') == pause_screen_as_before(
        screenshot=screenshot, screen_size=SCREEN_SIZE
    )
    assert overlay.rect == pygame.Rect((0, 0), SCREEN_SIZE)


def test_the_pause_text_follows_the_font_antialias_option(screenshot, mocker):
    """--no-font-antialias draws the PAUSED text hard-edged (BUGS.md #210)."""
    mocker.patch.dict(FontManager.OPTIONS, {'font_antialias': False})
    game = Scene(options={})
    game.screen_width, game.screen_height = SCREEN_SIZE  # the picture's own size

    overlay = PauseOverlay(game, screenshot)

    assert pygame.image.tobytes(overlay.image, 'RGB') == pause_screen_as_before(
        screenshot=screenshot, screen_size=SCREEN_SIZE, antialias=False
    )


def test_a_screenshot_smaller_than_the_screen_still_centres_on_the_screen(screenshot):
    """A custom screenshot need not be the screen's size; the layout follows the screen."""
    small_screenshot = screenshot.subsurface(pygame.Rect(0, 0, 200, 150)).copy()
    game = Scene(options={})
    game.screen_width, game.screen_height = SCREEN_SIZE  # the picture's own size
    overlay = PauseOverlay(game, small_screenshot)
    assert pygame.image.tobytes(overlay.image, 'RGB') == pause_screen_as_before(
        screenshot=small_screenshot, screen_size=SCREEN_SIZE
    )


def test_the_message_is_centred_and_the_pause_screen_has_no_hint(screenshot):
    """The message's rect is centred on the area; without hint_text there is no hint line."""
    message_rect, hint_rect = MessageScreen().text_rects(size=SCREEN_SIZE)
    assert message_rect.center == (SCREEN_SIZE[0] // 2, SCREEN_SIZE[1] // 2)
    assert hint_rect is None


def test_render_leaves_the_backdrop_alone(screenshot):
    """render() draws on a copy."""
    before = pygame.image.tobytes(screenshot, 'RGB')
    MessageScreen().render(backdrop=screenshot)
    assert pygame.image.tobytes(screenshot, 'RGB') == before


def test_the_pause_message_is_drawn_in_the_engines_vera_not_pygames_default_font(screenshot):
    """Gap: the pixel tests built their reference with the same font as the code.

    A font other than the engine's therefore passed. The message must be bold Vera, not
    freesansbold.
    """
    image = MessageScreen().render(backdrop=screenshot)
    message_rect, _ = MessageScreen().text_rects(size=screenshot.get_size())
    vera = bundled_font(bold=True, size=PAUSE_MESSAGE_FONT_SIZE, relative=True)
    default_font = pygame.font.Font(None, 72)

    assert message_rect.size == vera.size('PAUSED')
    assert message_rect.size != default_font.size('PAUSED')
    assert image.get_size() == screenshot.get_size()


@pytest.mark.parametrize(('font_size', 'font_dpi'), [(28, 72), (14, 144)])
def test_the_pause_message_follows_font_size_and_font_dpi(screenshot, mocker, font_size, font_dpi):
    """--font-size and --font-dpi reach the PAUSED text, as they reach every engine font."""
    default_width = MessageScreen().text_rects(size=SCREEN_SIZE)[0].width
    mocker.patch.dict(FontManager.OPTIONS, {'font_size': font_size, 'font_dpi': font_dpi})

    width = MessageScreen().text_rects(size=SCREEN_SIZE)[0].width

    assert width > default_width


def test_the_screens_fonts_are_made_once_not_per_draw(screenshot, mocker):
    """The hint font is cached: drawing a changed hint twice asks the font module for none."""
    screen = MessageScreen()
    screen.render(backdrop=screenshot)
    constructor = mocker.spy(pygame.font, 'Font')

    screen.render(backdrop=screenshot)
    screen.render(backdrop=screenshot)

    assert constructor.call_count == 0
