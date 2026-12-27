"""Font manager implementation.

This module contains the FontManager class for loading and managing fonts.
"""

from __future__ import annotations

import argparse
import logging
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Literal,
    Protocol,
    Self,
    cast,
    override,
    runtime_checkable,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from glitchygames.events.base import HashableEvent
    from glitchygames.scenes import Scene

import pygame
import pygame.freetype
from pydantic import BaseModel, ConfigDict

from glitchygames.checks import required
from glitchygames.engine_context import (
    ContextSlot,
    capture_dict_items,
    capture_set_items,
    current_context,
)
from glitchygames.fonts.fallback import fallback_for_name, pygame_default_font_path
from glitchygames.fonts.resolver import (
    CorruptBundledFontError,
    catalog_faces,
    game_font_package,
    resolve_font,
)
from glitchygames.fonts.shaping import (
    SHAPING_SCRIPT_TEXT,
    ShapedLine,
    build_shapes_text,
    needs_shaping,
    render_shaped_line,
    shaped_font,
)
from glitchygames.read_only_views import ReadOnlyView, ReadOnlyViews


@runtime_checkable
class GameFont(Protocol):
    """Protocol describing the font interface used throughout GlitchyGames.

    Both pygame.font.Font and pygame.freetype.Font satisfy this protocol. Their line heights
    differ in name (pygame.freetype has no get_linesize), so read one with ``line_height``.
    """

    def render(
        self,
        text: str,
        fgcolor: tuple[int, ...] = ...,
        bgcolor: tuple[int, ...] | None = None,
        **kwargs: Any,
    ) -> pygame.Surface | tuple[pygame.Surface, pygame.Rect]:
        """Render text to a surface."""
        ...

    def render_to(
        self,
        surf: pygame.Surface,
        dest: tuple[int, int],
        text: str,
        fgcolor: tuple[int, ...] = ...,
        **kwargs: Any,
    ) -> pygame.Rect:
        """Render text directly onto a surface."""
        ...

    def get_rect(self, text: str, **kwargs: Any) -> pygame.Rect:
        """Get the bounding rectangle for rendered text."""
        ...

    def size(self, text: str) -> tuple[int, int]:
        """Get the size of rendered text."""
        ...

    def get_metrics(self, text: str, size: float = 0) -> list[tuple[float, ...] | None]:
        """Get each character's metrics (pygame.freetype; the advance is at index 4)."""
        ...

    def metrics(self, text: str) -> list[tuple[int, ...] | None]:
        """Get each character's metrics (pygame.font; the advance is at index 4)."""
        ...


# The characters ink_extent renders to find a font's real rise and drop: Basic Latin, Latin-1,
# Latin Extended-A and -B, and Latin Extended Additional (Vietnamese stacked accents), then every
# character of the scripts the shaping helper draws (Arabic, Devanagari, Hebrew and Thai: marks
# above and below the line). A font lacking a script skips its characters (freetype) or draws
# them as boxes no taller than its line (pygame.font), so a Latin font's extent is unchanged.
INK_MEASURED_TEXT = (
    ''.join(
        chr(code)
        for first, last in ((0x21, 0x7E), (0xA1, 0x24F), (0x1E00, 0x1EFF))
        for code in range(first, last + 1)
    )
    + SHAPING_SCRIPT_TEXT
)


class InkExtent(BaseModel):
    """How far a font's ink reaches above and below its baseline, in pixels."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    rise: int  # Pixels from the line's top to its baseline: the highest glyph's top
    drop: int  # Pixels from the baseline to the line's bottom: the deepest glyph's bottom

    @property
    def height(self: Self) -> int:
        """The line's height: no glyph of the font reaches past it."""
        return self.rise + self.drop


def ink_extent(*, font: GameFont) -> InkExtent:
    """Measure how far the font's ink reaches above and below the baseline.

    pygame.freetype states its heights unreliably for accents: Vera 14 states 16 pixels
    (``get_sized_height``) and an 18-pixel glyph box, but its ink needs 17 ('A-grave' rises 14
    above the baseline, 'J' drops 3); pygame's own default font states 11 at 10 points and needs
    18. So each glyph it has in ``INK_MEASURED_TEXT`` is rendered and the highest and deepest
    kept: measure once per font, never every frame. On a desktop (2026-12-06) that took about
    1 ms for Vera, which has few of the glyphs, and 12 to 27 ms for Noto Sans or the Noto Sans
    Arabic fixture (more glyphs, larger sizes slower); a Pi or a loaded machine is slower still
    (a review measured 40 to 90 ms for Noto Sans). pygame.font puts every
    render's baseline at its ascent and clips ink above it (Vera 14's 'A-grave' loses its top
    pixel), but grows a render downwards for a deeper glyph (Vera 24's '_' makes it 29 pixels,
    its stated height 28): its rise is the ascent, its drop the deepest render below it.

    Args:
        font: A pygame.font or pygame.freetype font.

    Returns:
        The rise and drop.

    Raises:
        TypeError: The font is neither kind, so no line height can be read from it.

    """
    if isinstance(font, pygame.freetype.Font):
        rise = drop = 0
        for character in INK_MEASURED_TEXT:
            # None: the font has no glyph for it (it would draw a missing-glyph box)
            if font.get_metrics(character)[0] is None:
                continue
            ink = font.get_rect(character)
            rise = max(rise, ink.y)
            drop = max(drop, ink.height - ink.y)
        if rise + drop == 0:
            # A font with no Latin glyph at all: the heights it states
            return InkExtent(rise=font.get_sized_ascender(0), drop=-font.get_sized_descender(0))
        return InkExtent(rise=rise, drop=drop)
    if isinstance(font, pygame.font.Font):
        ascent = font.get_ascent()
        render_height = font.get_height()
        # pygame.font has metrics for every character (a missing one draws as a box): all count
        for character in INK_MEASURED_TEXT:
            render_height = max(render_height, font.size(character)[1])
        return InkExtent(rise=ascent, drop=render_height - ascent)
    message = f'no line height for a {type(font).__name__}: not a pygame.font or freetype font'
    raise TypeError(message)


class InkExtentKey(BaseModel):
    """What a measured ink extent depends on: the same key always measures the same.

    Attributes:
        font_system: Which renderer the font is.
        font_file: The font's file (master decision 5: never a name another game could resolve
            to another file).
        size: The font's size: a pygame.font point size, or a freetype size (points, or a
            (width, height) pair).
        style: For freetype, (style flags, resolution, antialiased); for pygame.font, (bold,
            italic, underline, strikethrough).
        shapes_text: Whether the build shapes text (shaped lines widen a freetype extent).
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    font_system: Literal['freetype', 'pygame.font']
    font_file: Path
    size: float | tuple[float, float]
    style: tuple[int | bool, ...]
    shapes_text: bool


# The ink extents measured with room for shaped lines (ink_extent_with_shaped_lines), per engine
# context, keyed on the font's file, size, style and font system: measuring renders every glyph
# of INK_MEASURED_TEXT (about 20 to 50 ms for Noto Sans at 14 pt), so every text box and every
# later scene in the same font reuses one measurement
INK_EXTENTS_SLOT: ContextSlot[dict[InkExtentKey, InkExtent]] = ContextSlot(
    name='glitchygames.fonts.font_manager.ink_extents',
    factory=dict,
    capture=capture_dict_items,
)


def ink_extent_key(*, font: GameFont) -> InkExtentKey | None:
    """Identify a font's measurement for the per-context cache.

    Args:
        font: A pygame.font or pygame.freetype font.

    Returns:
        The key, or None for a font with no known file (a pygame.font font FontManager did not
        make, pygame's default font, a system font found by name, a freetype font opened from a
        file object): nothing names it unambiguously, so it is measured each time, uncached.
    """
    font_file = font_file_of(font=font)
    if font_file is None:
        return None
    if isinstance(font, pygame.freetype.Font):
        # Read as freetype's own type: narrowing GameFont keeps the protocol's size() method
        freetype_font = cast('pygame.freetype.Font', font)
        return InkExtentKey(
            font_system='freetype',
            font_file=font_file,
            size=freetype_font.size,
            style=(freetype_font.style, freetype_font.resolution, freetype_font.antialiased),
            shapes_text=build_shapes_text(),
        )
    pygame_font = cast('pygame.font.Font', font)
    return InkExtentKey(
        font_system='pygame.font',
        font_file=font_file,
        size=pygame_font.point_size,
        style=(
            pygame_font.get_bold(),
            pygame_font.get_italic(),
            pygame_font.get_underline(),
            pygame_font.get_strikethrough(),
        ),
        shapes_text=build_shapes_text(),
    )


def ink_extent_with_shaped_lines(*, font: GameFont) -> InkExtent:
    """Measure the ink of a site's lines when some of them may be drawn by the shaping helper.

    A shaped line is drawn by pygame.font, of the same file and size, its baseline at that font's
    ascent; its marks can stack above and below where the font's own glyphs reach (Thai's sara i
    and thanthakhat over a letter). So for a freetype font with any glyph of a script the shaping
    helper draws, on a build that shapes, the extent is the larger of the font's own and the
    pygame.font font's, rise and drop each, whatever the text: the line height never changes
    while a line is typed. A font without those scripts (a Latin face) keeps its own extent: a
    line of its missing-glyph boxes is shaped, but its layout is unchanged. A pygame.font font's
    shaped lines are drawn by a font of its own file and size, so its own extent already holds
    them.

    Args:
        font: A pygame.font or pygame.freetype font.

    Returns:
        The rise and drop, measured once per engine context for each ``ink_extent_key``
        (``INK_EXTENTS_SLOT``); a font without a key is measured every call.

    """
    key = ink_extent_key(font=font)
    if key is None:
        return _measure_ink_with_shaped_lines(font=font)
    measured = current_context().value(slot=INK_EXTENTS_SLOT)
    if key not in measured:
        measured[key] = _measure_ink_with_shaped_lines(font=font)
    return measured[key]


def _measure_ink_with_shaped_lines(*, font: GameFont) -> InkExtent:
    """Measure the ink of a font's lines and its shaped lines (``ink_extent_with_shaped_lines``).

    Returns:
        The rise and drop.
    """
    extent = ink_extent(font=font)
    if not isinstance(font, pygame.freetype.Font) or not build_shapes_text():
        return extent
    # None per character the face lacks: a face with none of the scripts draws no shaped glyph
    if all(metrics is None for metrics in font.get_metrics(SHAPING_SCRIPT_TEXT)):
        return extent
    shaping_font = shaped_font(
        font_file=font_file_of(font=font),
        point_size=font_point_size_of(font=font),
        script=None,
        direction=pygame.DIRECTION_LTR,
    )
    # GameFont describes pygame.font fonts too (pygame's stubs differ): FontManager's own cast
    shaped_extent = ink_extent(font=cast('GameFont', shaping_font))
    return InkExtent(
        rise=max(extent.rise, shaped_extent.rise), drop=max(extent.drop, shaped_extent.drop)
    )


def line_height(*, font: GameFont) -> int:
    """Return the distance in pixels between lines of the font, so no glyph touches the next.

    Args:
        font: A pygame.font or pygame.freetype font.

    Returns:
        The line height in pixels (``ink_extent``'s height: measure once per font).

    """
    return ink_extent(font=font).height


from glitchygames.events import FontEvents, ResourceManager  # ruff: ignore[module-import-not-at-top-of-file]

log = logging.getLogger('game.fonts')
log.addHandler(logging.NullHandler())

# The bundled Bitstream Vera fonts (permissively licensed, see bitstream_vera/COPYRIGHT.TXT).
# This module lives in glitchygames/fonts/, next to bitstream_vera/ (bitmappy.spec bundles it
# at glitchygames/fonts/bitstream_vera for PyInstaller builds).
BUNDLED_FONT_DIRECTORY = Path(__file__).parent / 'bitstream_vera'

# The engine's default font: the bundled Vera, loaded from its file. Loading it never asks
# pygame for system fonts, so it needs no fontconfig scan (which warns when fc-list is missing
# or times out under load) and renders the same on every machine (BUGS.md #156).
DEFAULT_FONT_NAME = 'Vera'

# The size a font configuration that names none gets
DEFAULT_FONT_SIZE = 14

# fitted_font never chooses a size smaller than this
SMALLEST_FONT_SIZE = 8

# pygame.freetype's own default resolution, at which a size in points is a size in pixels.
# pygame.font has no resolution, so a pygame font's size is scaled by font_dpi / BASE_FONT_DPI
# (BUGS.md #210), and both font systems draw the same size at any --font-dpi.
BASE_FONT_DPI = 72

# --font-system's values: auto leaves each site on the renderer it always used (the widgets draw
# with pygame.freetype, the text_font sites with pygame.font); the other two force every site
FONT_SYSTEM_AUTO = 'auto'
FONT_SYSTEM_FREETYPE = 'freetype'
FONT_SYSTEM_PYGAME = 'pygame'
# The recording header field a run writes to say its ``font_system`` option is the three-value
# one. A recording without it is older (its ``freetype`` was then the default, which left the
# games' text lines on pygame.font), and replays it as ``auto`` (replay/driver.py
# apply_recorded_options)
FONT_SYSTEM_MEANING_HEADER_FIELD = 'font_system_meaning'
FONT_SYSTEM_THREE_VALUE_MEANING = 'three-value'

# The style options a font configuration may give, and the values used when neither it nor the
# engine's font options (_font_options()) give one. Antialiasing is on, as pygame.freetype's is.
FONT_STYLE_DEFAULTS: dict[str, bool | int] = {
    'font_bold': False,
    'font_italic': False,
    'font_antialias': True,
    'font_dpi': BASE_FONT_DPI,
}


@dataclass(frozen=True)
class FontSettings:
    """Everything a loaded font depends on: its name, size and style.

    Attributes:
        name: The font's name (a bundled font or a system font).
        size: The size in points (pixels at BASE_FONT_DPI).
        bold: Drawn bold (pygame.freetype's strong, pygame.font's set_bold).
        italic: Drawn italic (pygame.freetype's oblique, pygame.font's set_italic).
        antialias: pygame.freetype's antialiased; pygame.font antialiases per render call,
            so its callers pass FontManager.antialias().
        dpi: The resolution sizes are scaled at.
        game_package: The package whose font catalog the name is looked up in first, as the
            caller names it (a game's own code: ``font_config['game_package']``); None is the
            running game's (``current_game_package``). The font cache needs no part of it: a
            font made from a file is keyed on that file.

    """

    name: str
    size: int
    bold: bool
    italic: bool
    antialias: bool
    dpi: int
    game_package: str | None = None

    @property
    def cache_key(self) -> str:
        """The font cache key: two configurations share a font only if all fields match.

        Returns:
            The key (without the font system's prefix).

        """
        return (
            f'{self.name}_{self.size}_bold{int(self.bold)}_italic{int(self.italic)}'
            f'_antialias{int(self.antialias)}_dpi{self.dpi}'
        )

    @property
    def pygame_font_size(self) -> int:
        """The size to give pygame.font, which has no resolution of its own.

        Returns:
            The size scaled by dpi / BASE_FONT_DPI (at least 1).

        """
        return max(1, round(self.size * self.dpi / BASE_FONT_DPI))


# Each engine context's font options (glitchygames.engine_context; audit C13): the context's
# FontManager sets them from its game's options, so a game in another context never draws with
# this one's font, size, style or font system
FONT_OPTIONS_SLOT: ContextSlot[dict[str, Any]] = ContextSlot(
    name='glitchygames.fonts.font_manager.options',
    factory=dict,
    capture=capture_dict_items,
)


def _font_options() -> dict[str, Any]:
    """Return the current engine context's font options (the dict itself, changed in place).

    Returns:
        The options (empty until the context's FontManager or set_font_system sets them).

    """
    return current_context().value(slot=FONT_OPTIONS_SLOT)


# The catalog id of the font drawn when a named font cannot load
FALLBACK_FONT_ID = 'vera'


# The font files names resolved to, per engine context: (name in lower case, game package) to the
# verified path (or the file drawn in its place when it failed: bundled_font_path), or None for a
# name no catalog has (a system font). Resolving parses a catalog and hashes the file (about
# 0.7 ms), and get_font asks every frame, so each name resolves once per context and game.
RESOLVED_FONT_PATHS_SLOT: ContextSlot[dict[tuple[str, str | None], Path | None]] = ContextSlot(
    name='glitchygames.fonts.font_manager.resolved_paths',
    factory=dict,
    capture=capture_dict_items,
)


def current_game_package() -> str | None:
    """Return the top-level package of the game now running in this engine context.

    Read at call time from the current context's game engine: the package of the game it was
    given (``GameEngine(game=...)``), as the sound cache's game folder is (scenes/scene.py). Not
    the active scene: SceneManager runs a scene's ``setup()`` before making it active, and the
    engine's own scenes (pause, game over, dialogs) are in package ``glitchygames``. The imports
    are made here because the engine and replay packages import this module.

    The package is ``resolver.game_font_package``'s: the class's ``FONT_CATALOG_PACKAGE`` when
    it names one, else the class's own top-level package.

    Returns:
        The package name, or None when the context has no engine (or its engine no game), or
        the game is in the engine's own package (the engine's catalog is never a game's).

    """
    game = current_game_class()
    return None if game is None else game_font_package(game_class=game)


def current_game_class() -> type[Scene] | None:
    """Return the scene class the game engine of this engine context was given, if any.

    Read at call time, as ``current_game_package`` reads it (its docstring: why not the active
    scene). A built game (``GameEngine(game=<scene>)``) answers with its class.

    Returns:
        The class, or None when the context has no engine, or its engine no game.

    """
    from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT

    game_engine = current_context().value(slot=CURRENT_ENGINE_SLOT).engine
    if game_engine is None or game_engine.game is None:
        return None
    game = game_engine.game
    return game if isinstance(game, type) else type(game)


def bundled_font_path(
    *, font_name: str, missing_reason: str | None = None, game_package: str | None = None
) -> Path | None:
    """Return the file of a font the engine knows, or None when the name is not in a catalog.

    The game's own font catalog answers first, then the engine's (``fonts/resolver.py``). The game
    is the one the caller names (``game_package``: a game's own code knows its catalog, so a scene
    it builds with no engine running still draws its face), else the running game
    (``current_game_package``).
    A catalog name whose face is not on disk (not downloaded, or refused for a license artifact)
    is drawn by the face the fallback chain answers (``glitchygames/fonts/fallback.py``: by its
    role and scripts, ending at Vera), logged once at WARNING; it is never a system font. A name
    that resolves to a file that cannot be used (a bundled file whose SHA-256 differs from
    its catalog's, or one that cannot be read) never stops the game (the owner, 2026-12-05): one
    ERROR names the font and the reason, and the name means Vera's file from then on in this
    engine context and game, or pygame's own default font's when Vera is the one that failed.

    Args:
        font_name: A font name, in any case (e.g. 'Vera', 'VeraBd', 'noto-sans-regular').
        missing_reason: Why the caller already knows the face is missing (the loader's failed
            download): the one WARNING names it in place of the resolver's reason. Used only when
            the name is first resolved in this context and game.
        game_package: The package whose catalog is the game's, as the caller names it; None is
            the running game's.

    Returns:
        The font's verified file (or the file drawn in its place), or None for a name no catalog
        of this game holds (a system font).

    """
    if game_package is None:
        game_package = current_game_package()
    memo_key = (font_name.lower(), game_package)
    resolved_paths = current_context().value(slot=RESOLVED_FONT_PATHS_SLOT)
    if memo_key not in resolved_paths:
        try:
            resolved_paths[memo_key] = _resolved_or_fallback_path(
                font_name=font_name, game_package=game_package, missing_reason=missing_reason
            )
        except CorruptBundledFontError, OSError:
            # Remembered like any answer, so the broken file is not read again on every call
            replacement = (
                pygame_default_font_path()
                if memo_key[0] == FALLBACK_FONT_ID
                else _default_font_path()
            )
            # The traceback's last line names the file and the reason
            log.exception('Engine font %r failed; drawing with %s', memo_key[0], replacement)
            resolved_paths[memo_key] = replacement
    return resolved_paths[memo_key]


def _resolved_or_fallback_path(
    *, font_name: str, game_package: str | None, missing_reason: str | None
) -> Path | None:
    """Resolve a name, or let the fallback chain answer for a catalog face not on disk.

    Returns:
        The resolved file, the chain's face's file, or None for a name in no catalog.
    """
    resolution = resolve_font(
        font_name=font_name, game_package=game_package, missing_reason=missing_reason
    )
    if resolution.path is not None:
        return resolution.path
    answer = fallback_for_name(
        font_name=font_name,
        game_package=game_package,
        reason=missing_reason or '; '.join(resolution.reasons),
    )
    return None if answer is None else answer.path


def _default_font_path() -> Path:
    """Return the file of the ``vera`` face, the fallback when a named font cannot load.

    Returns:
        The path, through the same resolver call as any other name (pygame's default font's
        file when Vera's cannot be used: ``bundled_font_path``).

    """
    return required(
        bundled_font_path(font_name=FALLBACK_FONT_ID), what='the bundled Vera font file'
    )


# The fonts whose system font could not load (SysFont raised), per engine context: the font
# system's prefix and the settings' key (``'pygame_' + FontSettings.cache_key``). Such a font is
# drawn from the ``vera`` file, which a game's catalog may override, so it is made and keyed as a
# font of that file (font_source_file); remembered so SysFont is not asked again on every call.
# A failed system font is remembered for the life of the context (SysFont is never asked again).
SYSTEM_FONT_FALLBACKS_SLOT: ContextSlot[set[str]] = ContextSlot(
    name='glitchygames.fonts.font_manager.system_font_fallbacks',
    factory=set,
    capture=capture_set_items,
)


def font_source_file(*, prefix: str, settings: FontSettings) -> Path | None:
    """Return the file a font of these settings is made from in this engine context and game.

    Args:
        prefix: The font system's prefix (``''`` or ``'pygame_'``).
        settings: The font's settings.

    Returns:
        The file the name resolves to (``bundled_font_path``); for a system font whose load
        failed here, the ``vera`` file drawn in its place; None for a system font (pygame finds
        its file).

    """
    font_path = bundled_font_path(font_name=settings.name, game_package=settings.game_package)
    if font_path is not None:
        return font_path
    fallbacks = current_context().value(slot=SYSTEM_FONT_FALLBACKS_SLOT)
    return _default_font_path() if f'{prefix}{settings.cache_key}' in fallbacks else None


def font_cache_key(*, prefix: str, settings: FontSettings, font_path: Path | None) -> str:
    """Return the key of a font in ``FontManager._font_cache``.

    The cache is process-wide and a game's catalog can change which file a name means, so every
    font made from a file is keyed on that file's path as well as its settings, whichever way the
    file was chosen (a catalog name, or the ``vera`` file drawn for a system font that could not
    load: ``font_source_file``): two games (or two engine contexts, each resolving a name afresh)
    never share a font of different files. Only a font pygame found by name (a system font, one
    file for the whole process) keeps its settings-only key.

    Args:
        prefix: The font system's prefix (``''``, ``'pygame_'`` or ``'text_<system>_'``).
        settings: The font's settings.
        font_path: The file the font was made from, or None for a system font.

    Returns:
        The key.

    """
    key = f'{prefix}{settings.cache_key}'
    return key if font_path is None else f'{key}@{font_path}'


# The text helpers the engine, its games and its tools share
# (plans/2026-11-20-game-code-into-the-engine.md, sub-plan 1; were copies in Mr. Muncher's
# scenery.py and Zombies' text.py). The text sites that draw a line of text with an engine font
# (screens, HUDs, the debug overlay, the demos) ask bundled_font, so --font-name, --font-dpi and
# --font-system reach them, and --font-size reaches those whose size is relative (Zombies and Mr.
# Muncher keep absolute sizes); the widgets (TextSprite and the rest) ask FontManager.get_font() and
# the channel 3 digit loads pygame.font itself, hard-edged on purpose. bundled_font's fonts are
# FontManager's cached ones (one per configuration).


class TextFont:
    """An engine font as the text sites that draw lines of text use it, in the selected system.

    ``--font-system`` has three values, and ``FontManager.text_font`` picks this wrapper's mode
    from it:

    - ``auto`` (the default): pygame.font, as these sites always drew. A pass-through: ``render``
      returns pygame.font's own surface and ``size``, ``get_height`` and ``get_ascent`` are its
      own, so pixels and rects are byte-identical to using the pygame.font font directly.
    - ``pygame``: the same font, with every render padded to one pixel more than the font's
      height (``pad_to_line_height``), so lines of different letters share a baseline when
      centered. Text sprites are that pixel taller than under ``auto``.
    - ``freetype``: pygame.freetype's render, on a line box that is pygame.font's height and
      ascent (the metrics font), so a line has the height pygame.font gave it. Freetype does not
      kern as SDL_ttf does, so its ink and pygame.font's advance differ; the surface is as wide as
      both the advance and the ink (and the ink's left bearing), so no glyph is ever clipped, and
      ink that reaches past the line grows the render equally above and below
      (``level_on_line_box``). A text sprite's rect can therefore differ from ``auto``'s by a
      pixel or two in width or height.

    Calls: ``render``, ``size``, ``get_height``, ``get_ascent``, ``get_linesize``, ``point_size``.
    Fonts are never restyled: antialiasing is the font's own, which is the engine's setting
    (``FontManager.antialias()``) for every font FontManager makes, so a freetype font does not
    read ``render``'s ``antialias`` argument.

    Cost (measured 2026-11-23 on this machine, Vera 14, 'Press SPACE to start', repeated
    renders, microseconds each): ``auto`` 3.5, ``pygame`` 6.5, ``freetype`` 12.9 (33.5 before the
    metrics twin's ``size`` was remembered per text). The HUD and overlay lines are drawn every
    frame, so only an explicit ``freetype`` pays the larger cost.
    """

    def __init__(
        self: Self,
        *,
        font: GameFont,
        metrics_font: pygame.font.Font | None = None,
        padded: bool = False,
    ) -> None:
        """Wrap a font.

        Args:
            font: FontManager's font (freetype or pygame.font).
            metrics_font: For a freetype font, the pygame.font font of the same file, size and
                style, whose size, height and ascent the line takes. None for a pygame.font font
                (its own metrics).
            padded: For a pygame.font font, pad every render to the font's height plus one
                (``--font-system pygame``); False passes pygame.font's render through (``auto``).

        """
        self.font = font
        self.is_freetype = hasattr(font, 'render_to')
        self.metrics_font = metrics_font
        self.padded = padded
        self._measures: dict[str, tuple[int, int]] = {}

    @property
    def _line_metrics(self: Self) -> pygame.font.Font:
        return (
            self.metrics_font
            if self.metrics_font is not None
            else cast('pygame.font.Font', self.font)
        )

    @property
    def point_size(self: Self) -> int:
        """The font's size in points (as FontManager scaled it for --font-dpi).

        Returns:
            The size.

        """
        return self._line_metrics.point_size

    def get_ascent(self: Self) -> int:
        """Return the pixels from the line's top to the baseline.

        Returns:
            The ascent.

        """
        return self._line_metrics.get_ascent()

    def get_height(self: Self) -> int:
        """Return the line's height in pixels.

        Returns:
            pygame.font's height, plus the pixel ``pad_to_line_height`` adds when padded.

        """
        return self._line_metrics.get_height() + (1 if self.padded else 0)

    def get_linesize(self: Self) -> int:
        """Return the distance between lines (the line's height).

        Returns:
            The line size.

        """
        return self.get_height()

    def _measure(self: Self, text: str) -> tuple[int, int]:
        """Return pygame.font's own size of a text (remembered: SDL_ttf's measure is not free).

        Args:
            text: The text.

        Returns:
            The width and height pygame.font measures.

        """
        if text not in self._measures:
            if len(self._measures) >= MEASURES_KEPT:
                self._measures.clear()
            self._measures[text] = self._line_metrics.size(text)
        return self._measures[text]

    def size(self: Self, text: str) -> tuple[int, int]:
        """Return the size a line of text renders at.

        Args:
            text: The text.

        Returns:
            Under ``auto``, pygame.font's own size, a pixel taller than its line for some texts
            (empty text included). Under ``pygame`` and ``freetype``, pygame.font's width and the
            line's height, the same for every text.

        """
        if not self.padded and not self.is_freetype:
            return self._measure(text)
        return self._measure(text)[0], self.get_height()

    def render(
        self: Self,
        text: str,
        *,
        antialias: bool = True,
        color: tuple[int, ...] = (255, 255, 255),
    ) -> pygame.Surface:
        """Render a line of text, transparent behind it.

        Args:
            text: The text.
            antialias: pygame.font's flag (freetype fonts carry their own setting).
            color: The text's color.

        Returns:
            The line: ``size(text)`` large, or larger when freetype's ink needs more room.

            A line that needs shaping is the shaping helper's render (``shaped_line``), its
            top (so its baseline, at the same file's pygame.font ascent) at the line's top.

        """
        shaped = shaped_line(font=self, text=text, color=color, antialias=antialias)
        if shaped is not None:
            if self.padded:
                return pad_to_line_height(font=self._line_metrics, text_surface=shaped.surface)
            return shaped.surface
        if self.is_freetype:
            ink_surface, _ink_rect = cast(
                'tuple[pygame.Surface, pygame.Rect]',
                self.font.render(text, fgcolor=color),
            )
            return level_on_line_box(
                font=self.font,
                text=text,
                ink_surface=ink_surface,
                layout=(
                    self._measure(text)[0],
                    self.get_ascent(),
                    self.get_height() - self.get_ascent(),
                ),
            )
        pygame_font = cast('pygame.font.Font', self.font)
        rendered = pygame_font.render(text, antialias=antialias, color=color)
        if self.padded:
            return pad_to_line_height(font=pygame_font, text_surface=rendered)
        return rendered


# How many texts' measures a TextFont remembers before it starts again
MEASURES_KEPT = 256


def font_file_of(
    *, font: GameFont | TextFont | pygame.font.Font | pygame.freetype.Font
) -> Path | None:
    """Return the file a font was loaded from, which the shaping helper draws a line with.

    Args:
        font: A pygame.freetype font, a pygame.font font or a TextFont.

    Returns:
        A freetype font's path; for a pygame.font font FontManager made, the file it resolved for
        the font's configuration (``FontManager.PYGAME_FONT_FILES``); a TextFont's font's; None
        for any other font (a system font pygame.font found by name), which the shaping helper
        draws with pygame's default font.

    """
    if isinstance(font, TextFont):
        return font_file_of(font=font.font)
    if isinstance(font, pygame.freetype.Font):
        return Path(font.path) if font.path else None
    if isinstance(font, pygame.font.Font):
        return FontManager.PYGAME_FONT_FILES.get(font)
    return None


def font_point_size_of(
    *, font: GameFont | TextFont | pygame.font.Font | pygame.freetype.Font
) -> int:
    """Return a font's size as the pygame.font size the shaping helper draws it at.

    Args:
        font: A pygame.freetype font, a pygame.font font or a TextFont.

    Returns:
        A TextFont's or pygame.font font's ``point_size`` (FontManager scaled it for
        --font-dpi). A freetype font's size is a float or a (width, height) pair, in points at
        its resolution: the height is taken, scaled by resolution / BASE_FONT_DPI as
        ``FontSettings.pygame_font_size`` scales a pygame.font size, and rounded (at least 1).

    Raises:
        TypeError: The font is none of these.

    """
    if isinstance(font, TextFont):
        return font.point_size
    if isinstance(font, pygame.freetype.Font):
        size = font.size
        height = size[1] if isinstance(size, tuple) else size
        return max(1, round(float(height) * font.resolution / BASE_FONT_DPI))
    if isinstance(font, pygame.font.Font):
        return font.point_size
    message = f'no point size for a {type(font).__name__}: not a pygame.font or freetype font'
    raise TypeError(message)


def shaped_line(
    *, font: GameFont | TextFont, text: str, color: tuple[int, ...], antialias: bool
) -> ShapedLine | None:
    """Draw a line with the shaping helper when it needs shaping: every text site asks first.

    The one place the text sites (TextFont.render, so render_line and TextLine; render_label,
    so TextSprite; MultiLineTextBox) decide between the shaping helper and their own render.

    Args:
        font: The site's font, whose file and size the line is shaped in.
        text: The line.
        color: The text's color.
        antialias: Whether to smooth the edges.

    Returns:
        The shaped line (``render_shaped_line`` for the font's file and size), or None when
        the line does not need shaping (or this build does not shape): the site then draws it
        with its own render, as before.

    """
    if not needs_shaping(text=text):
        return None
    return render_shaped_line(
        font_file=font_file_of(font=font),
        point_size=font_point_size_of(font=font),
        text=text,
        color=color,
        antialias=antialias,
    )


# The bundled family's faces by (bold, italic), and the style each bundled name already has: a
# bundled name asked bold or italic (by the site or by --font-bold and --font-italic) loads the
# file of the combined style
BUNDLED_FACES: dict[tuple[bool, bool], str] = {
    (False, False): 'Vera',
    (True, False): 'VeraBd',
    (False, True): 'VeraIt',
    (True, True): 'VeraBI',
}
BUNDLED_FACE_STYLES: dict[str, tuple[bool, bool]] = {
    'vera': (False, False),
    'verabd': (True, False),
    'verait': (False, True),
    'verabi': (True, True),
}


def bundled_font(*, bold: bool, size: int, relative: bool = False) -> TextFont:
    """Return the engine's font at a size, honoring every font option.

    At the default options this is Bitstream Vera (Vera Bold when ``bold``), loaded from its
    file. A --font-name that is a catalog id (the game's own catalog, then the engine's, e.g.
    noto-sans-regular) picks that face (bold asked of Vera is VeraBd); any other name is a system
    font, bold when asked. --font-bold and --font-italic pick Vera's real bold and italic faces;
    on any other catalog id they embolden or slant that face synthetically (picking the family's
    real bold or italic member is a to-do: plans/future-work.md). The size is scaled by
    --font-dpi, and by --font-size too when ``relative`` (a site whose size is a proportion of the
    default size, ``DEFAULT_FONT_SIZE``).
    --font-system picks the renderer: ``auto`` (the default) pygame.font, ``pygame`` pygame.font
    with lines padded to a shared baseline, ``freetype`` pygame.freetype (see ``TextFont``); the
    result is a ``TextFont`` in every case. The font is cached: asking again returns the same
    font, which callers never restyle (tests/test_shared_font_cache_guard.py).

    Args:
        bold: A bold face rather than the regular one.
        size: The point size (at the default --font-size, when ``relative``).
        relative: Scale the size by --font-size / DEFAULT_FONT_SIZE.

    Returns:
        The font.

    """
    options = _font_options()
    name = options.get('font_name') or DEFAULT_FONT_NAME
    font_size = relative_font_size(size=size) if relative else size
    font_config: dict[str, Any] = {'font_name': name, 'font_size': font_size}
    # --font-bold and --font-italic count as asked by the site, so a site that did not ask for
    # bold looks as one that did under --font-bold (Vera's real bold face; another catalog id is
    # emboldened by the renderer)
    bold = bold or bool(options.get('font_bold'))
    italic = bool(options.get('font_italic'))
    bundled_style = BUNDLED_FACE_STYLES.get(name.lower())
    if bundled_style is None:
        if bold:
            font_config['font_bold'] = True
    else:
        font_config['font_name'] = BUNDLED_FACES[
            bold or bundled_style[0], italic or bundled_style[1]
        ]
        # The face is the style: FontManager must not embolden or slant it again
        font_config['font_bold'] = False
        font_config['font_italic'] = False
    return FontManager.text_font(font_config=font_config)


def screen_font(*, bold: bool, size: int) -> TextFont:
    """Return the font the engine's own screens draw the running game's text in.

    The game names it once, ``Scene.SCREEN_FONT`` on the class it gives the engine (a catalog
    id, declared like ``FONTS``). None, the default (or no engine, or no game), is the engine's
    current font: ``bundled_font(bold=bold, size=size, relative=True)``, so a game naming none
    draws exactly as before. A named face is drawn as it is (never emboldened for ``bold``; the
    player's --font-bold still reaches it, as it reaches any catalog face), at ``size`` scaled by
    --font-size; a pixel face's size is then rounded to the nearest multiple of its grid (ties
    up), never under one cell, so its glyphs stay whole pixels at about the size the screen meant
    (the owner, 2026-12-07: rounding down only shrank the text). Used by the pause screen's message
    (``ui/message_screen.py``) and the game-over screen's lines (``CenteredLineSprite``).

    Args:
        bold: Whether the engine's font is asked for bold (the engine's own face only).
        size: The size at the default --font-size.

    Returns:
        The font (the engine's cached one for its configuration).

    """
    game = current_game_class()
    font_id = None if game is None else game.SCREEN_FONT
    if font_id is None:
        return bundled_font(bold=bold, size=size, relative=True)
    font_size = relative_font_size(size=size)
    grid = face_grid(font_id=font_id)
    if grid is not None:
        font_size = max(grid, (font_size + grid // 2) // grid * grid)
    return FontManager.text_font(font_config={'font_name': font_id, 'font_size': font_size})


def face_grid(*, font_id: str) -> int | None:
    """Return a catalog face's pixel grid, looked up as the running game resolves its fonts.

    Args:
        font_id: The face's catalog id (any case).

    Returns:
        The grid of a pixel face, or None for a face without one or an id no catalog holds.

    """
    wanted = font_id.lower()
    for _catalog, entry in catalog_faces(game_package=current_game_package()):
        if entry.id == wanted:
            return entry.grid
    return None


def relative_font_size(*, size: int) -> int:
    """Return a size that is a proportion of the default size, scaled by --font-size.

    Args:
        size: The size at the default --font-size (``DEFAULT_FONT_SIZE``).

    Returns:
        The size at the current --font-size (at least 1).

    """
    font_size = _font_options().get('font_size') or DEFAULT_FONT_SIZE
    return max(1, round(size * font_size / DEFAULT_FONT_SIZE))


def relative_font(*, size: int) -> GameFont:
    """Return the engine's font (freetype, or pygame.font under --font-system pygame) at a size.

    The size is relative: --font-size scales it, --font-dpi scales it again, --font-name picks
    the face. Use it, not a per-call ``size=`` (only pygame.freetype fonts take one: it raised on
    a pygame.font font), for text sized differently from the default font.

    Args:
        size: The size at the default --font-size.

    Returns:
        The cached font.

    """
    font_name = _font_options().get('font_name') or DEFAULT_FONT_NAME
    return FontManager.get_font(
        font_config={'font_name': font_name, 'font_size': relative_font_size(size=size)}
    )


def level_on_line_box(
    *,
    font: GameFont,
    text: str,
    ink_surface: pygame.Surface,
    fill_color: tuple[int, ...] | None = None,
    layout: tuple[int, int, int] | None = None,
) -> pygame.Surface:
    """Put a freetype render on the font's line box, so every label shares one baseline.

    pygame.freetype crops a render to its ink: "Save" is 10 pixels tall and "gyp" 11, with
    their baselines at rows 10 and 8. Centering each on its ink moved the baseline by a pixel
    or two with the letters (Bitmappy's "New", "Save" and "Load" sat at different heights). The
    ink is copied onto a surface as tall as the font's line (ascender plus descender), its
    baseline at the ascender, so centering that surface centers the line, never the ink. Ink that
    reaches past the line (accented capitals: 'ÀÉÇ' on Vera 14 rises 14 pixels above the baseline
    to the ascender's 13) grows the box equally above and below, so nothing is cut off and the
    baseline stays where it is relative to the box's center.

    Args:
        font: The freetype font the text was rendered with.
        text: The text.
        ink_surface: The render, or a larger transparent surface with the ink at its top left
            (what render_to draws on); it is cropped to the ink's size.
        fill_color: The color behind the text (None: transparent).
        layout: The surface's width (the text's advance, with the ink at its left bearing), the
            pixels from the line's top to its baseline, and from the baseline to its bottom
            (None: the ink's own width at the left edge, the font's ascender and the depth of
            its descender).

    Returns:
        A surface of the ink's width (or the layout's) and the line's height.

    """
    freetype_font = cast('pygame.freetype.Font', font)
    ink_bounds = freetype_font.get_rect(str(text))
    # Size 0 is the font's own size (the stubs ask for the argument)
    advance_width, ascender, descender_depth = (
        (None, freetype_font.get_sized_ascender(0), -freetype_font.get_sized_descender(0))
        if layout is None
        else layout
    )
    ink = ink_surface.subsurface(pygame.Rect((0, 0), ink_bounds.size).clip(ink_surface.get_rect()))
    overhang = max(0, ink_bounds.y - ascender, (ink_bounds.height - ink_bounds.y) - descender_depth)
    ascender += overhang
    line_height = ascender + descender_depth + overhang
    if advance_width is None:
        surface_width, left = max(ink.get_width(), 1), 0
    else:
        # The ink may start left of the origin or run past the advance (freetype does not kern as
        # SDL_ttf does): shift right past any left overhang and widen to hold both
        shift = max(0, -ink_bounds.x)
        left = ink_bounds.x + shift
        surface_width = max(advance_width + shift, left + ink.get_width())
    line_surface = pygame.Surface((surface_width, line_height), pygame.SRCALPHA)
    if fill_color is not None:
        line_surface.fill(fill_color)
    # The ink's baseline row is its bounds' y (freetype's get_rect: the ink's top above the
    # baseline); the line's baseline is the ascender
    line_surface.blit(ink, (left, ascender - ink_bounds.y))
    return line_surface


def pad_to_line_height(*, font: pygame.font.Font, text_surface: pygame.Surface) -> pygame.Surface:
    """Pad a pygame.font render to the font's line height, its top (so its baseline) unchanged.

    SDL_ttf sizes a render by its glyphs: at size 12, "Sale" is 14 pixels tall and "Sgyp" 15
    (the font reports 14), with the same ascent, so centering both put their baselines a pixel
    apart on some rows. Every render is padded to one more than the font's height, which no
    bundled glyph run exceeds (measured: sizes 10 to 25). A taller render (a system font from
    ``--font-name`` may have one) goes on a surface that is the line plus twice the excess, the
    render at the excess from the top, so the baseline stays at the same place relative to the
    surface's center.

    Args:
        font: The pygame.font font the text was rendered with.
        text_surface: The render.

    Returns:
        The render itself when it is already that tall, else a copy on a taller surface.

    """
    line_height = font.get_height() + 1
    # A taller render sits below as much extra space as it is taller than the line, and gets the
    # same again under it: the baseline then keeps its distance from the surface's center
    overhang = max(0, text_surface.get_height() - line_height)
    if overhang == 0 and text_surface.get_height() == line_height:
        return text_surface
    line_surface = pygame.Surface(
        (text_surface.get_width(), line_height + 2 * overhang), pygame.SRCALPHA
    )
    line_surface.blit(text_surface, (0, overhang))
    return line_surface


def render_label(*, font: GameFont, text: str, color: tuple[int, int, int]) -> pygame.Surface:
    """Render a label with either font system, on the font's line box (transparent behind).

    Args:
        font: A freetype or pygame.font font.
        text: The text.
        color: Its color.

    Returns:
        The label's surface: as tall as the font's line, so centered labels share a baseline.

    """
    shaped_label = render_shaped_label(font=font, text=text, color=color)
    if shaped_label is not None:
        return shaped_label
    if hasattr(font, 'render_to'):
        ink_surface, _ink_rect = cast(
            'tuple[pygame.Surface, pygame.Rect]', font.render(text, fgcolor=color)
        )
        return level_on_line_box(font=font, text=text, ink_surface=ink_surface)
    return pad_to_line_height(
        font=cast('pygame.font.Font', font),
        text_surface=cast('pygame.font.Font', font).render(
            text, antialias=FontManager.antialias(), color=color
        ),
    )


def render_shaped_label(
    *, font: GameFont, text: str, color: tuple[int, ...]
) -> pygame.Surface | None:
    """Render a label that needs shaping on the font's line box, as render_label does any other.

    For a freetype font the box is the font's line (ascender plus descender depth) with the
    shaped baseline on the ascender, grown equally above and below when the shaped line reaches
    past it (as ``level_on_line_box`` grows a freetype render's); for a pygame.font font it is
    ``pad_to_line_height``'s.

    Args:
        font: A freetype or pygame.font font.
        text: The text.
        color: Its color.

    Returns:
        The label's surface (transparent behind the text), or None when the text does not need
        shaping.

    """
    shaped = shaped_line(font=font, text=text, color=color, antialias=FontManager.antialias())
    if shaped is None:
        return None
    if not hasattr(font, 'render_to'):
        return pad_to_line_height(font=cast('pygame.font.Font', font), text_surface=shaped.surface)
    freetype_font = cast('pygame.freetype.Font', font)
    # Size 0 is the font's own size (the stubs ask for the argument)
    ascender = freetype_font.get_sized_ascender(0)
    descender_depth = -freetype_font.get_sized_descender(0)
    shaped_height = shaped.surface.get_height()
    overhang = max(0, shaped.ascent - ascender, shaped_height - shaped.ascent - descender_depth)
    ascender += overhang
    line_surface = pygame.Surface(
        (max(shaped.surface.get_width(), 1), ascender + descender_depth + overhang),
        pygame.SRCALPHA,
    )
    line_surface.blit(shaped.surface, (0, ascender - shaped.ascent))
    return line_surface


def fitted_font(*, texts: Sequence[str], width: int, largest: int, bold: bool = True) -> TextFont:
    """Return the largest bundled font, up to a size, in which every text fits a width.

    Sizes are tried from ``largest`` down to one above ``SMALLEST_FONT_SIZE``; when none fits,
    the font is ``SMALLEST_FONT_SIZE``, even if the texts are still too wide. With no texts,
    every text fits, so the font is ``largest``.

    Args:
        texts: The texts that must fit.
        width: The width they must fit, in pixels.
        largest: The largest size wanted.
        bold: Vera Bold (the default) rather than Vera.

    Returns:
        The font.

    """
    for size in range(largest, SMALLEST_FONT_SIZE, -1):
        font = bundled_font(bold=bold, size=size)
        if all(font.size(text)[0] <= width for text in texts):
            return font
    return bundled_font(bold=bold, size=SMALLEST_FONT_SIZE)


def render_line(*, font: TextFont, text: str, color: tuple[int, int, int]) -> pygame.Surface:
    """Render a line of text, antialiased as the current engine context's fonts are.

    Args:
        font: The font.
        text: The text.
        color: Its color.

    Returns:
        The rendered line, with per-pixel alpha (see ``TextFont.render``).

    """
    return font.render(text, antialias=FontManager.antialias(), color=color)


class FontManager(ResourceManager, metaclass=ReadOnlyViews):
    """A font manager for handling fonts in the game.

    Supports both pygame.font and pygame.freetype font systems:

    Examples:
        # Use the default font system (--font-system auto: freetype for the widgets' fonts)
        font = FontManager.get_font()

        # Force pygame.font
        font = FontManager.get_font(font_system='pygame')

        # Force pygame.freetype
        font = FontManager.get_font(font_system='freetype')

        # Change the current engine context's default system
        FontManager.set_font_system(font_system='freetype')
        font = FontManager.get_font()  # Now uses freetype by default

        # Check current system
        system = FontManager.get_font_system()  # Returns "auto", "pygame" or "freetype"

    """

    # The current context's font options (audit C13), read on the class or on a manager; a
    # read-only view of the context's dict, which readers may change in place
    OPTIONS = ReadOnlyView[dict[str, Any], dict[str, Any]](
        read_current=lambda _owner: _font_options(),
        read_own=lambda _manager: _font_options(),
        write_instead=(
            "the current context's font options in place (FontManager.OPTIONS.update(...)) "
            'or FontManager.set_font_system(...)'
        ),
    )
    RENDER_CACHE: ClassVar[dict[str, Any]] = {}
    _font_cache: ClassVar[dict[str, GameFont]] = {}
    # The file each pygame.font font made here was loaded from (pygame.font's fonts do not say;
    # a line that needs shaping is drawn from the font's file: font_file_of). Process-wide, as
    # the font cache is: a font is made of one file. Weak keys: a font no one holds is dropped.
    PYGAME_FONT_FILES: ClassVar[weakref.WeakKeyDictionary[pygame.font.Font, Path]] = (
        weakref.WeakKeyDictionary()
    )

    class FontProxy(FontEvents, ResourceManager):
        """A font proxy."""

        # A proxy belongs to its manager: each construction is a new one (ResourceManager)
        SHARES_INSTANCE: ClassVar[bool] = False

        def __init__(self: Self, game: object = None) -> None:
            """Initialize the font proxy.

            Args:
                game (object): The game object.

            """
            super().__init__(game=game)
            self.game: Any = game
            self.proxies: list[Any] = [self.game, pygame.freetype]

        @override
        def on_font_changed_event(self: Self, event: HashableEvent) -> None:
            """Handle font changed event.

            Args:
                event (pygame.event.Event): The event to handle.

            """
            self.game.on_font_changed_event(event)

    def __init__(self: Self, game: object = None) -> None:
        """Initialize the font manager.

        Args:
            game (object): The game object (the scene manager): its ``engine_options`` give
                the default font options.

        """
        super().__init__(game=game)
        self.game: Any = game

        # Register pygame.freetype (imported at module top, so always available)
        pygame.freetype.init()
        log.info('Freetype Font Cache Size: %s', pygame.freetype.get_cache_size())
        log.info(
            'Freetype Font Default Resolution: %s',
            pygame.freetype.get_default_resolution(),
        )

        # Set up the default options: this context's (audit C13)
        font_options = _font_options()
        font_options['font_name'] = self.game.engine_options['font_name']
        font_options['font_size'] = self.game.engine_options['font_size']
        # A style option the game's options leave out gets the engine's default (antialiasing
        # on), so options not built by the engine's parser still load fonts
        for style_option, default_value in FONT_STYLE_DEFAULTS.items():
            font_options[style_option] = self.game.engine_options.get(style_option, default_value)

        # Set font system based on command line argument
        font_system: str = self.game.engine_options.get('font_system', FONT_SYSTEM_AUTO)
        font_options['font_system'] = font_system
        log.info('Font system initialized: %s', font_system)

        # --font-dpi reaches each font as its own resolution (_styled_freetype_font,
        # _freetype_font_constructor), never pygame's one default per process, which every
        # other context's fonts would draw at (audit S8, plans/2026-10-25-engine-context.md)

        # Ideas:
        #
        # Pre-generate font cache based on settings that are provided.
        # Indexed by the letter they represent.
        # a -> <font name>
        # What about bold, italic, bold + italic, anti-aliased?
        # Maybe we can generate all combinations?
        # Allow caller to pass in a font settings blob and generate.
        # A progress bar class that integrates with tqdm?

        # Ideally, I'd like to support both modes.
        #
        # https://www.pygame.org/docs/ref/font.html
        # To use the pygame.freetypeEnhanced pygame module for loading
        # and rendering computer fonts based pygame.ftfont as pygame.fontpygame
        # module for loading and rendering fonts define the environment variable
        # PYGAME_FREETYPE before the first import of pygamethe top level pygame
        # package. Module pygame.ftfont is a pygame.fontpygame module for loading
        # and rendering fonts compatible module that passes all but one of the font
        # module unit tests: it does not have the UCS-2 limitation of the SDL_ttf
        # based font module, so fails to raise an exception for a code point greater
        # than 'uFFFF'. If pygame.freetypeEnhanced pygame module for loading and
        # rendering computer fonts is unavailable then the SDL_ttf font module
        # will be loaded instead.

        # Set up proxies: the font proxy first, then pygame.freetype
        self.proxies: list[Any] = [FontManager.FontProxy(game=game), pygame.freetype]

    @classmethod
    def args(cls, parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
        """Add font options to the argument parser.

        Args:
            parser (argparse.ArgumentParser): The argument parser.

        Returns:
            argparse.ArgumentParser

        """
        group = parser.add_argument_group('Font Options')

        group.add_argument(
            '--font-name',
            default=DEFAULT_FONT_NAME,
            help=(
                f'Font to use (default: the bundled {DEFAULT_FONT_NAME}; a name is first looked up '
                "in the font catalog, the game's own then the engine's, e.g. noto-sans-regular or "
                "press-start-2p-regular, and only otherwise among the system's fonts)"
            ),
        )
        group.add_argument(
            '--font-size',
            type=int,
            default=14,
            help=(
                'size of the default font, and the scale of every other engine text size, in '
                f'proportion to {DEFAULT_FONT_SIZE} (--font-size 28 draws text twice as large) '
                '(default: %(default)s)'
            ),
        )
        # The style options apply to every font the manager loads, unless the font's own
        # configuration gives a value (BUGS.md #210)
        group.add_argument(
            '--font-bold',
            action='store_true',
            default=FONT_STYLE_DEFAULTS['font_bold'],
            help='draw text bold',
        )
        group.add_argument(
            '--font-italic',
            action='store_true',
            default=FONT_STYLE_DEFAULTS['font_italic'],
            help='draw text italic',
        )
        # On by default (pygame.freetype's own default), so --no-font-antialias turns it off
        group.add_argument(
            '--font-antialias',
            action=argparse.BooleanOptionalAction,
            default=FONT_STYLE_DEFAULTS['font_antialias'],
            # Every text the engine, its games and its tools draw follows it, except the
            # channel 3 screen's digit (backgrounds.py), hard-edged on purpose
            help='antialias text (default: %(default)s)',
        )
        group.add_argument(
            '--font-dpi',
            type=int,
            default=FONT_STYLE_DEFAULTS['font_dpi'],
            help=(
                'the resolution, in dots per inch, font sizes are scaled at (a size is in pixels '
                f'at {BASE_FONT_DPI}) (default: %(default)s)'
            ),
        )
        group.add_argument(
            '--font-system',
            choices=[FONT_SYSTEM_AUTO, FONT_SYSTEM_PYGAME, FONT_SYSTEM_FREETYPE],
            default=FONT_SYSTEM_AUTO,
            help=(
                'Font system: auto (default: each site keeps the renderer it always used, widgets '
                "with freetype and the games' and screens' lines with pygame), or freetype or "
                'pygame to draw every site with it (under pygame each line is one pixel taller, '
                "and under freetype a line can differ from pygame's by a pixel in size)"
            ),
        )

        return parser

    @classmethod
    def font(cls, font_config: dict[str, Any] | None = None) -> GameFont:
        """Return a font object (pygame.freetype; see ``_freetype_font_and_file``).

        Args:
            font_config (dict | None): The font configuration.

        Returns:
            GameFont

        """
        return cls._freetype_font_and_file(font_config=font_config)[0]

    @classmethod
    def pygame_font(cls, font_config: dict[str, Any] | None = None) -> GameFont:
        """Return a regular pygame font object for compatibility with UI components.

        Args:
            font_config (dict | None): The font configuration.

        Returns:
            GameFont: A regular pygame font object.

        """
        return cls._pygame_font_and_file(font_config=font_config)[0]

    # PyInstaller-compiled games fall back to the bundled Vera.ttf font
    # since system font paths are not available in frozen environments.
    @classmethod
    def _freetype_font_and_file(
        cls, *, font_config: dict[str, Any] | None
    ) -> tuple[GameFont, Path | None]:
        """Return a pygame.freetype font object, and the file it is keyed on.

        If the font requested can't be found then bitstream_vera will be loaded instead.

        Note that if you are trying to package your game with pyinstaller, you'll need to bundle
        your game's fonts with the pyinstaller invocation.  Make sure you have distribution
        rights to the fonts you're including with your game.

        bitstream_vera is a permissively licensed font that can be used with your game.

        Args:
            font_config (dict | None): The font configuration.

        Returns:
            The font, and its file (``_cached_font_and_file``).

        """
        settings = cls.font_settings(font_config)

        def from_file(font_path: Path) -> GameFont:
            return cast('GameFont', _styled_freetype_font(font_path=font_path, settings=settings))

        def system_font() -> GameFont:
            # SysFont picks a bold or italic face when the system has one and asks the
            # constructor to embolden or slant only when it has none.
            # BUG: pygame's documentation claims that passing None as the font name will load
            # the default font, but this raises TypeError ("not a file object") in
            # PyInstaller-packaged games, where SysFont does not work: _cached_font_and_file
            # then draws the bundled Vera.ttf at the size asked (BUNDLED_FONT_DIRECTORY says
            # where bitmappy.spec bundles it).
            return cast(
                'GameFont',
                pygame.freetype.SysFont(
                    name=settings.name,
                    size=settings.size,
                    bold=settings.bold,
                    italic=settings.italic,
                    constructor=_freetype_font_constructor(settings=settings),
                ),
            )

        return cls._cached_font_and_file(
            prefix='', settings=settings, from_file=from_file, system_font=system_font
        )

    @classmethod
    def _pygame_font_and_file(
        cls, *, font_config: dict[str, Any] | None
    ) -> tuple[GameFont, Path | None]:
        """Return a pygame.font font object, and the file it is keyed on.

        Args:
            font_config (dict | None): The font configuration.

        Returns:
            The font, and its file (``_cached_font_and_file``).

        """
        settings = cls.font_settings(font_config)

        def from_file(font_path: Path) -> GameFont:
            pygame_font = pygame.font.Font(font_path, settings.pygame_font_size)
            pygame_font.set_bold(settings.bold)
            pygame_font.set_italic(settings.italic)
            FontManager.PYGAME_FONT_FILES[pygame_font] = font_path
            return cast('GameFont', pygame_font)

        def system_font() -> GameFont:
            # SysFont picks a bold or italic face when the system has one, and emboldens or
            # slants the font itself when it has none. When it fails, _cached_font_and_file
            # draws the bundled Vera, as the freetype path does (pygame's own default font,
            # freesansbold, would be a different face from every other text)
            return cast(
                'GameFont',
                pygame.font.SysFont(
                    settings.name,
                    settings.pygame_font_size,
                    bold=settings.bold,
                    italic=settings.italic,
                ),
            )

        return cls._cached_font_and_file(
            prefix='pygame_', settings=settings, from_file=from_file, system_font=system_font
        )

    @classmethod
    def _cached_font_and_file(
        cls,
        *,
        prefix: str,
        settings: FontSettings,
        from_file: Callable[[Path], GameFont],
        system_font: Callable[[], GameFont],
    ) -> tuple[GameFont, Path | None]:
        """Return the cached font of a font system and settings, made on first use, and its file.

        The one path of ``font`` and ``pygame_font``: the font is made from the file
        ``font_source_file`` gives and cached under that file (``font_cache_key``). A system
        font (no file) is asked of pygame; when that fails, this context remembers the failure
        (``SYSTEM_FONT_FALLBACKS_SLOT``) and the font is made, and keyed, as one of the ``vera``
        file this game resolves, never under the system font's settings-only key.

        Args:
            prefix: The font system's prefix (``''`` or ``'pygame_'``).
            settings: The font's settings.
            from_file: Makes the font from a file.
            system_font: Asks pygame for the system font of the settings' name.

        Returns:
            The font, and the file it is keyed on (None for a system font pygame found).

        """
        font_path = font_source_file(prefix=prefix, settings=settings)
        cache_key = font_cache_key(prefix=prefix, settings=settings, font_path=font_path)
        if cache_key in cls._font_cache:
            return cls._font_cache[cache_key], font_path

        log.info('Loading Font: %s', settings.name)
        log.info('Font Size: %s', settings.size)

        # A bundled font loads from its file: no system font scan (BUGS.md #156).
        if font_path is not None:
            loaded_font = from_file(font_path)
        else:
            try:
                loaded_font = system_font()
            except TypeError, FileNotFoundError:
                log.info('Loading Font: Built-In')
                fallbacks = current_context().value(slot=SYSTEM_FONT_FALLBACKS_SLOT)
                fallbacks.add(f'{prefix}{settings.cache_key}')
                # font_source_file now gives the vera file: made and keyed as that file's font
                return cls._cached_font_and_file(
                    prefix=prefix, settings=settings, from_file=from_file, system_font=system_font
                )
        cls._font_cache[cache_key] = loaded_font
        return loaded_font, font_path

    @classmethod
    def text_font(cls, *, font_config: dict[str, Any]) -> TextFont:
        """Return a cached TextFont of a font configuration, in the font system the options select.

        ``--font-system auto`` gives pygame.font (these sites' own renderer), ``pygame`` the same
        padded to a shared baseline, ``freetype`` pygame.freetype's render (see ``TextFont``).
        The TextFont is keyed on the file of the font it draws with, as that font was made
        (``_font_and_file``: a system font that failed drew this game's ``vera`` file, and a
        freetype font that failed is drawn with pygame.font). A call looks up the key of the
        file it expects first (``font_source_file`` of the font system: one resolution, the
        per-frame path) and builds only on a miss, storing under the made font's key; a font
        whose made file differs from the expected one is rebuilt from its cached fonts each call,
        never served another file's TextFont.

        Args:
            font_config: The font configuration.

        Returns:
            The font, one per configuration, font system and file.

        """
        settings = cls.font_settings(font_config)
        font_system = _font_options().get('font_system', FONT_SYSTEM_AUTO)
        uses_freetype = font_system == FONT_SYSTEM_FREETYPE
        prefix = f'text_{font_system}_'
        expected_key = font_cache_key(
            prefix=prefix,
            settings=settings,
            font_path=font_source_file(
                prefix='' if uses_freetype else 'pygame_', settings=settings
            ),
        )
        if expected_key in cls._font_cache:
            return cast('TextFont', cls._font_cache[expected_key])

        pygame_font, pygame_file = cls._pygame_font_and_file(font_config=font_config)
        if uses_freetype:
            drawing_font, drawing_file = cls._font_and_file(
                use_freetype=True, font_config=font_config
            )
            text_font = TextFont(
                font=drawing_font, metrics_font=cast('pygame.font.Font', pygame_font)
            )
        else:
            drawing_file = pygame_file
            text_font = TextFont(font=pygame_font, padded=font_system == 'pygame')
        made_key = font_cache_key(prefix=prefix, settings=settings, font_path=drawing_file)
        # Another call may have made it under this key already (its expected file differed)
        return cast('TextFont', cls._font_cache.setdefault(made_key, cast('GameFont', text_font)))

    @classmethod
    def antialias(cls) -> bool:
        """Return whether text is antialiased: --font-antialias, on unless turned off.

        pygame.font chooses antialiasing on each render call, so every caller that draws
        with a pygame.font font passes this (freetype fonts carry it themselves). Text that
        must stay hard-edged whatever the setting passes False with a comment saying why.

        Returns:
            The engine's antialias setting (True when no engine has set the options).

        """
        return cls.font_settings().antialias

    @classmethod
    def font_settings(cls, font_config: dict[str, Any] | None = None) -> FontSettings:
        """Return the settings a font configuration asks for, without changing the configuration.

        An empty or missing configuration asks for the engine's default font (the current
        context's font options). A name or size the configuration leaves out gets
        DEFAULT_FONT_NAME or DEFAULT_FONT_SIZE; a style option it leaves out gets the engine's
        option, then FONT_STYLE_DEFAULTS, so --font-bold and the rest reach every font.
        ``game_package`` names the package whose font catalog the name is looked up in first (a
        game's own code naming its catalog); left out, it is the running game's.

        Args:
            font_config: The font configuration.

        Returns:
            The font's settings.

        """
        font_options = _font_options()
        source = font_config or font_options

        def option(key: str, *, default: bool | int) -> bool | int:
            for options in (source, font_options):
                value = options.get(key)
                if value is not None:
                    return value
            return default

        return FontSettings(
            name=source.get('font_name') or DEFAULT_FONT_NAME,
            size=source.get('font_size') or DEFAULT_FONT_SIZE,
            bold=bool(option('font_bold', default=FONT_STYLE_DEFAULTS['font_bold'])),
            italic=bool(option('font_italic', default=FONT_STYLE_DEFAULTS['font_italic'])),
            antialias=bool(option('font_antialias', default=FONT_STYLE_DEFAULTS['font_antialias'])),
            dpi=int(option('font_dpi', default=FONT_STYLE_DEFAULTS['font_dpi'])),
            game_package=source.get('game_package'),
        )

    @classmethod
    def get_font(
        cls,
        font_system: Literal['pygame', 'freetype'] | None = None,
        font_config: dict[str, Any] | None = None,
    ) -> GameFont:
        """Get a font object, choosing between pygame.font and pygame.freetype.

        Args:
            font_system: Either "pygame" or "freetype". If None, use the default preference.
            font_config: The font configuration.

        Returns:
            pygame.font.Font | pygame.freetype.Font: The requested font object.

        """
        if font_system is None:
            # The widgets' fonts are freetype under auto and freetype, pygame.font under pygame
            use_freetype: bool = cls.get_font_system() != FONT_SYSTEM_PYGAME
        else:
            use_freetype = font_system != FONT_SYSTEM_PYGAME

        return cls._font_and_file(use_freetype=use_freetype, font_config=font_config)[0]

    @classmethod
    def _font_and_file(
        cls, *, use_freetype: bool, font_config: dict[str, Any] | None
    ) -> tuple[GameFont, Path | None]:
        """Return a font of a font system, pygame.font when freetype fails, and its file.

        Args:
            use_freetype: Try pygame.freetype first (else pygame.font only).
            font_config: The font configuration.

        Returns:
            The font, and the file it is keyed on (``_cached_font_and_file``).

        """
        # Try freetype first, fall back to pygame if it fails
        if use_freetype:
            try:
                return cls._freetype_font_and_file(font_config=font_config)
            except (TypeError, FileNotFoundError, OSError) as e:
                log.info('Freetype font failed, falling back to pygame: %s', e)
        return cls._pygame_font_and_file(font_config=font_config)

    @classmethod
    def set_font_system(cls, font_system: Literal['auto', 'pygame', 'freetype']) -> None:
        """Set the default font system preference.

        Args:
            font_system: "auto" (each site keeps its renderer), "pygame" or "freetype" (every
                site uses it).

        """
        _font_options()['font_system'] = font_system
        log.info('Font system set to: %s', font_system)

    @classmethod
    def get_font_system(cls) -> str:
        """Get the current font system preference.

        Returns:
            str: "auto", "freetype" or "pygame" as set; "auto" (the default) before any is set.
                It is the one record of the font system, so it cannot contradict itself.

        """
        return str(_font_options().get('font_system', FONT_SYSTEM_AUTO))

    @classmethod
    def compare_font_systems(
        cls,
        text: str = 'Hello World',
        size: int = 24,
    ) -> dict[str, dict[str, Any]]:
        """Compare both font systems side by side.

        Args:
            text (str): Text to render for comparison.
            size (int): Font size for comparison.

        Returns:
            dict: Information about both font systems.

        """
        config: dict[str, Any] = {'font_size': size}

        # Get pygame.font. Its render takes (text, antialias, color) positionally, not
        # freetype's fgcolor keyword (which raised TypeError on a real pygame.font.Font).
        pygame_font = cast('pygame.font.Font', cls.get_font('pygame', config))
        pygame_surface: pygame.Surface = pygame_font.render(text, cls.antialias(), (255, 255, 255))

        # Get pygame.freetype
        freetype_font = cls.get_font('freetype', config)
        freetype_render_result = freetype_font.render(text, fgcolor=(255, 255, 255))
        freetype_surface: pygame.Surface = (
            freetype_render_result[0]
            if isinstance(freetype_render_result, tuple)
            else freetype_render_result
        )

        return {
            'pygame': {
                'font': pygame_font,
                'surface': pygame_surface,
                'size': pygame_surface.get_size(),
                'type': 'pygame.font.Font',
            },
            'freetype': {
                'font': freetype_font,
                'surface': freetype_surface,
                'size': freetype_surface.get_size(),
                'type': 'pygame.freetype.Font',
            },
        }


def _styled_freetype_font(
    *, font_path: Path | str | None, settings: FontSettings
) -> pygame.freetype.Font:
    """Return a freetype font from a file, at the settings' size, resolution and style.

    Args:
        font_path: The font file (None: pygame's own default font).
        settings: The font's settings.

    Returns:
        The font.

    """
    freetype_font = pygame.freetype.Font(
        file=font_path, size=settings.size, resolution=settings.dpi
    )
    freetype_font.strong = settings.bold
    freetype_font.oblique = settings.italic
    freetype_font.antialiased = settings.antialias
    return freetype_font


def _freetype_font_constructor(*, settings: FontSettings) -> Callable[..., pygame.freetype.Font]:
    """Return a constructor for pygame.freetype.SysFont that keeps the settings' resolution.

    SysFont calls it with the matched file, the size and whether it must embolden or slant
    (False when it found a bold or italic face; pygame's sysfont.SysFont).

    Args:
        settings: The font's settings.

    Returns:
        The constructor.

    """

    def construct(
        font_path: str | None,
        size: int,
        # SysFont calls it positionally
        bold: bool,  # ruff: ignore[boolean-type-hint-positional-argument]
        italic: bool,  # ruff: ignore[boolean-type-hint-positional-argument]
    ) -> pygame.freetype.Font:
        freetype_font = pygame.freetype.Font(file=font_path, size=size, resolution=settings.dpi)
        freetype_font.strong = bold
        freetype_font.oblique = italic
        freetype_font.antialiased = settings.antialias
        return freetype_font

    return construct
