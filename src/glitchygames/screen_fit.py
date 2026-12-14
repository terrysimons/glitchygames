"""A game's default window that fits the screen: ``DEFAULT_RESOLUTION = FitScreen(aspect=...)``.

A game may declare its default window as a fixed size, ``DEFAULT_RESOLUTION = (1920, 1080)``, or
as the largest size of an aspect ratio that fits the screen, ``FitScreen(aspect=(16, 9))``. A
fixed size larger than the screen opens a window larger than the screen, which runs off its edge:
pygame's windowed ``SCALED`` scales only by whole factors with nearest filtering
(``SDL_RenderSetIntegerScale``), so a 1920x1080 window on a 1728x1117-point screen opens at
scale 1, 1920 points wide, and is cut off rather than resampled (measured on the cocoa driver,
2026-11-24: 800x480 opened at 2x, 1600x960; a resize adds bars, never a fractional stretch). A
fit is the largest window of the aspect that is whole on the screen.

How the fit is resolved, once, as the engine starts (``GameEngine.__init__``, after
``pygame.init()``, before the window opens):

- The desktop is display 0's (``pygame.display.get_desktop_sizes()[0]``): pygame opens its
  window there unless told otherwise, and the engine never tells it otherwise.
- pygame-ce 2.5.8 reports neither the desktop's usable area (SDL's
  ``SDL_GetDisplayUsableBounds``: the desktop less a menu bar, taskbar or dock) nor a window's
  title bar (``SDL_GetWindowBordersSize``): its ``display`` module offers only
  ``get_desktop_sizes`` and ``get_desktop_refresh_rates``, and neither ``pygame._sdl2`` nor
  ``pygame.Window`` has them (checked 2026-11-24). Reaching SDL's functions would take ctypes
  against pygame's bundled SDL library, which the engine does not do. So the fit keeps a stated
  margin instead: ``SCREEN_FIT_VERTICAL_MARGIN`` pixels of height for a menu bar or taskbar and
  the title bar (macOS: a 24-point menu bar, 33 to 37 on a notched display, and a 28-point title
  bar: the owner's 1728x1117 screen has a usable 1728x1084, measured 2026-11-24; Windows at 100%
  scaling: a 48-pixel taskbar and a 31-pixel title bar), and none of the width
  (``SCREEN_FIT_HORIZONTAL_MARGIN``), as windows there have no side borders that take room. A
  dock or taskbar on the side, or a large dock below, is not allowed for.
- The size is the largest exact multiple of the aspect (reduced to lowest terms) inside that
  area with both sides even, so the window's center is a whole pixel; on a desktop smaller than
  the margins, the aspect's smallest even size.
- SDL's dummy and offscreen drivers (``--headless``, the test harness) have no real desktop
  (dummy reports 1024x768 whatever the machine): there the fit is that of
  ``REFERENCE_DESKTOP_SIZE``, 1920x1080, so tests and recordings are the same on every machine
  (16:9: 1728x972). A driver reporting no display at all uses the reference too.

What the fit resolves to is the run's ``--resolution`` from then on: a recording stores it, and a
replay opens its window at the recording's ``screen_size`` as for any other size
(``glitchygames.replay.driver.apply_recorded_screen_size``), never fitting again.

A window that ends up larger than the desktop all the same (a fixed default or ``--resolution``
too large, a resize, or a move to a smaller display) logs one WARNING per window size and
desktop, naming both sizes and the remedy
(``GameEngine._warn_when_the_window_is_larger_than_the_desktop``, against
``desktop_size_of_the_window`` of the display the window is on); never on the dummy or offscreen
driver, nor in a headless run. A move to another display does not fit the window
again: the fit is the run's resolution, recorded and replayed as it was resolved.
"""

from __future__ import annotations

import math
from typing import Final, Self, override

import pygame
from pydantic import BaseModel, ConfigDict, StrictInt, field_validator

# Height kept free of the window, in the desktop's units, for what pygame-ce cannot report: a
# menu bar or taskbar and the window's title bar (see the module docstring for the platforms'
# sizes it covers)
SCREEN_FIT_VERTICAL_MARGIN: Final = 96
# Width kept free of the window: none, as windows on the desktops above take no room at the sides
SCREEN_FIT_HORIZONTAL_MARGIN: Final = 0
# The desktop a fit is made on where SDL's driver has none (dummy, offscreen), so the result is
# the same on every machine
REFERENCE_DESKTOP_SIZE: Final = (1920, 1080)
# SDL's video drivers with no real desktop to fit
DRIVERS_WITHOUT_A_DESKTOP: Final = frozenset({'dummy', 'offscreen'})
# Both sides of a fit are even: a step of the reduced aspect is taken an even number of times
EVEN_STEP: Final = 2


class FitScreen(BaseModel):
    """A default window: the largest size of an aspect ratio that fits the screen.

    Declared on a game's scene class, ``DEFAULT_RESOLUTION = FitScreen(aspect=(16, 9))``; the
    engine resolves it to whole pixels once, as it starts (``fitted_resolution``).

    Attributes:
        aspect: The (width, height) ratio, two positive integers (``(16, 9)``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    aspect: tuple[StrictInt, StrictInt]

    @field_validator('aspect')
    @classmethod
    def _both_sides_positive(cls, aspect: tuple[int, int]) -> tuple[int, int]:
        """Refuse a side that is not positive.

        Args:
            aspect: The declared ratio.

        Returns:
            The ratio, unchanged.

        Raises:
            ValueError: If a side is zero or negative.

        """
        if min(aspect) <= 0:
            message = f'both sides of the aspect must be positive, got {aspect!r}'
            raise ValueError(message)
        return aspect

    @override
    def __str__(self: Self) -> str:
        """Say what the default is, as ``--help`` shows it (``fits the screen at 16:9``).

        Returns:
            The description.

        """
        width, height = self.aspect
        return f'fits the screen at {width}:{height}'


def fitted_size(*, fit: FitScreen, desktop_size: tuple[int, int]) -> tuple[int, int]:
    """Return the largest even size of the fit's aspect inside a desktop less the margins.

    Args:
        fit: The declared fit.
        desktop_size: The desktop's (width, height).

    Returns:
        The window's (width, height): exactly the aspect, both sides even.

    """
    divisor = math.gcd(*fit.aspect)
    aspect_width, aspect_height = (side // divisor for side in fit.aspect)
    usable_width = desktop_size[0] - SCREEN_FIT_HORIZONTAL_MARGIN
    usable_height = desktop_size[1] - SCREEN_FIT_VERTICAL_MARGIN
    steps = min(usable_width // aspect_width, usable_height // aspect_height)
    # Reduced to lowest terms, at least one side of the aspect is odd: only an even number of
    # steps makes both sides even
    steps = max(EVEN_STEP, steps - steps % EVEN_STEP)
    return (aspect_width * steps, aspect_height * steps)


def video_driver_name() -> str:
    """Return the name of the video driver the display runs on (``'cocoa'``, ``'dummy'``, ...).

    The fit's own read of it, so a test can give the fit another driver while the rest of the
    engine sees the real one.

    Returns:
        SDL's name for the driver.

    """
    return pygame.display.get_driver()


def desktop_size_for_fit() -> tuple[int, int]:
    """Return the desktop a fit is made on: display 0's, or the reference one without a desktop.

    The display must be started (``pygame.init()``).

    Returns:
        The desktop's (width, height).

    """
    desktop_size = desktop_size_of_the_window()
    if desktop_size is None:
        return REFERENCE_DESKTOP_SIZE
    return desktop_size


def desktop_size_of_the_window(*, display_index: int = 0) -> tuple[int, int] | None:
    """Return the desktop of the display the window is on, to check that the window fits it.

    In the same units as ``pygame.display.get_window_size()``: points on macOS (measured on the
    cocoa driver with a hidden window, 2026-11-24: desktop 1728x1117, an 800x480 SCALED window
    1600x960). pygame-ce 2.5.8 cannot ask which display a window is on (SDL's
    ``SDL_GetWindowDisplayIndex`` is not exposed): the window opens on display 0, where pygame
    puts it (the fit's desktop above), and the engine follows it from there by the
    ``display_index`` of each WINDOWDISPLAYCHANGED the live window system sends as it moves
    (``GameEngine.process_window_event``; never a recording's, which names another machine's
    display).

    Args:
        display_index: The display the window is on (0, where it opens, by default).

    Returns:
        The desktop's (width, height), or None where the driver has no real desktop (dummy,
        offscreen), reports no display, or has no display of that index (a replay serves the
        recording machine's index, and this machine may have fewer displays).

    """
    if video_driver_name() in DRIVERS_WITHOUT_A_DESKTOP:
        return None
    desktop_sizes = pygame.display.get_desktop_sizes()
    if not 0 <= display_index < len(desktop_sizes):
        return None
    width, height = desktop_sizes[display_index]
    return (int(width), int(height))


def fitted_resolution(*, fit: FitScreen) -> str:
    """Resolve a fit on this display to a ``--resolution`` value (``'1728x972'``).

    Args:
        fit: The declared fit.

    Returns:
        ``WIDTHxHEIGHT``.

    """
    width, height = fitted_size(fit=fit, desktop_size=desktop_size_for_fit())
    return f'{width}x{height}'
