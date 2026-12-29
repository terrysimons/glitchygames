"""BitmappySprite and singleton sprite classes for Glitchy Games Engine.

This module contains:
- BitmappySprite: Sprite that loads from TOML config files
- Singleton: Generic singleton pattern
- SingletonBitmappySprite: Singleton sprite for mouse pointers, etc.
- FocusableSingletonBitmappySprite: Singleton sprite with keyboard focus
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NoReturn, Self, cast, override

if TYPE_CHECKING:
    from collections.abc import Mapping

    from glitchygames.events.base import (
        HashableEvent,
        MouseButtonEvent,
        MouseMotionEvent,
        MouseWheelEvent,
    )

    from .animated import AnimatedSprite
    from .frame import SpriteFrame

import pygame

from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.engine_context import ContextSlot, capture_dict_items, current_context

from .constants import DEFAULT_FILE_FORMAT
from .pixel_utils import (
    PADDING_GLYPH,
    colors_of_codes,
    create_alpha_surface,
    glyph_text_codes,
    normalize_pixel_rows,
)
from .sprite import Sprite
from .sprite_file_schema import validate_sprite_file
from .sprite_text import surface_rgba_pixels
from .sprite_toml import (
    CURRENT_SPRITE_FORMAT_VERSION,
    parse_sprite_toml,
    parse_sprite_toml_with_repairs,
    transparency_key_repairs,
)

LOG = logging.getLogger('game.sprites')


def _glyph_colors(rows: list[str], color_map: Mapping[str, Any]) -> list[list[Any]]:
    """Return each row's pixel colors, drawing a glyph missing from color_map as magenta.

    Magenta is the TOML transparency key, so an unknown glyph draws a transparent pixel. Both
    static loaders go through here, so they agree (BUGS.md #178 item 2); each unknown glyph is
    logged once per call.

    Args:
        rows: The pixel rows, one glyph per pixel.
        color_map: Glyph to color.

    Returns:
        The colors, row by row.

    """
    unknown_glyphs: set[str] = set()

    def color_of_glyph(glyph: str) -> object:
        if glyph in color_map:
            return color_map[glyph]
        unknown_glyphs.add(glyph)
        return TRANSPARENCY_KEY_COLOR

    flat_colors = colors_of_codes(
        codes=glyph_text_codes(''.join(rows)), color_of_glyph=color_of_glyph
    )
    colors: list[list[Any]] = []
    start = 0
    for row in rows:
        colors.append(flat_colors[start : start + len(row)])
        start += len(row)
    _warn_unknown_glyphs(unknown_glyphs)
    return colors


def _warn_unknown_glyphs(unknown_glyphs: set[str]) -> None:
    """Log the glyphs a sprite's colors lack, once, as drawn transparent (nothing if none).

    Args:
        unknown_glyphs: The glyphs the color map does not hold.

    """
    if unknown_glyphs:
        LOG.warning(
            "Pixel glyphs %s are not in the sprite's colors; drawing them transparent (the key)",
            sorted(unknown_glyphs),
        )


# Error message constants for TRY003 compliance
_ERR_CANNOT_CREATE_SURFACE = "Can't create Surface(({width}, {height}))."
_ERR_ANIMATED_SPRITE_USE_CORRECT_CLASS = (
    'File {filename} contains animated sprite data. '
    'Use AnimatedSprite class instead of BitmappySprite.'
)
_ERR_UNSUPPORTED_FORMAT_TOML_ONLY = (
    'Unsupported file format: {file_format}. Only TOML format is supported.'
)
_ERR_UNSUPPORTED_FORMAT = 'Unsupported format: {file_format}'


class BitmappySprite(Sprite):
    """A sprite that loads from a Bitmappy config file."""

    DEBUG: bool = False
    DEFAULT_SURFACE_W = 42
    DEFAULT_SURFACE_H = 42
    DEFAULT_SURFACE = pygame.Surface((DEFAULT_SURFACE_W, DEFAULT_SURFACE_H))

    def __init__(  # ruff: ignore[too-many-arguments]
        self: Self,
        x: float = 0,
        y: float = 0,
        width: float = 32,
        height: float = 32,
        *,
        name: str | None = None,
        filename: str | None = None,
        focusable: bool = False,
        parent: object | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Subclass to load sprite files.

        Args:
            x: the x coordinate of the sprite.
            y: the y coordinate of the sprite.
            width: the width of the sprite.
            height: the height of the sprite.
            name: optional, the name of the sprite.
            filename: optional, the BitmappySprite config to load.
            focusable: optional, whether or not the sprite can receive focus.
            parent: optional, the parent of the sprite.
            groups: optional, the sprite groups to add the sprite to.

        Raises:
            error: If a Surface cannot be created with the given dimensions.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        # Initialize before super().__init__() because subclass __init__
        # methods may call update_text() or update() before returning,
        # and those methods check is_active.
        self.is_active: bool = False
        self.focusable: bool = focusable
        self.filename: str = filename or ''
        # Pixel data, which every save writes (_sprite_to_save)
        self.pixels: list[tuple[int, ...]] = []
        self.pixels_across: int = int(width)
        self.pixels_tall: int = int(height)
        # The sprite a file loaded as, kept whole: a save writes the pixels into its current
        # frame and saves it, so the file's other frames, alpha, glyphs, hitboxes and comments
        # all survive; see bugs/2026-11-25-bitmappy-sprite-load-leaves-pixels-empty.md
        self._loaded_sprite: AnimatedSprite | None = None

        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            parent=parent,
            groups=groups,
        )

        # Try to load a file if one was specified, otherwise
        # if a width and height is specified, make a surface.
        if filename:
            (self.image, self.rect, self.name) = self.load(filename=filename)
            self.width = self.rect.width
            self.height = self.rect.height

        elif self.width and self.height:
            # Keep convert()'s result: the converted copy has the display's format (#173.5)
            self.image = pygame.Surface((self.width, self.height)).convert()
        else:
            raise pygame.error(
                _ERR_CANNOT_CREATE_SURFACE.format(width=self.width, height=self.height),
            )

        self.rect = self.image.get_rect()
        self.parent = parent
        self.rect.x = x
        self.rect.y = y
        self.proxies = [self.parent]

    def load(
        self: Self,
        filename: str | None = None,
    ) -> tuple[pygame.Surface, pygame.FRect | pygame.Rect, str]:
        """Load a sprite from a Bitmappy config file using the factory.

        Returns:
            tuple[pygame.Surface, pygame.FRect | pygame.Rect, str]: The result.

        Raises:
            ValueError: If the factory cannot load the file and no filename was given for the
                static-only fallback.

        """
        self.log.debug('=== Starting load from %s ===', filename)

        # Use the factory to load sprite (always returns AnimatedSprite now)
        from .factory import SpriteFactory

        try:
            animated_sprite = SpriteFactory.load_sprite(filename=filename)
        except ValueError as e:
            # If factory fails, fall back to old static-only loading
            self.log.debug('Factory failed, falling back to static-only loading: %s', e)
            if filename is None:
                message = 'filename must be provided for static-only loading'
                raise ValueError(message) from e
            loaded = self._load_static_only(filename)
            # No sprite to keep: the save writes these pixels as a sprite of its own
            self._loaded_sprite = None
            self.pixels = list(surface_rgba_pixels(surface=loaded[0]))
            (self.pixels_across, self.pixels_tall) = loaded[0].get_size()
            return loaded

        # Convert AnimatedSprite to BitmappySprite format: a copy of its current image, and
        # its current frame's pixels, which every save writes
        self.image = animated_sprite.image.copy()
        self._loaded_sprite = animated_sprite
        self._take_pixels_of_the_frame(frame=self._loaded_frame_or_none())

        self.rect = self.image.get_rect()
        self.name = animated_sprite.name
        self.width = self.rect.width
        self.height = self.rect.height
        return (self.image, self.rect, self.name)

    def _loaded_frame_or_none(self: Self) -> SpriteFrame | None:
        """Return the loaded sprite's current frame.

        Returns:
            The frame, or None when no file was loaded or the file is the empty sprite (no
            frames).

        """
        if self._loaded_sprite is None:
            return None
        frames = self._loaded_sprite.animation_data.get(self._loaded_sprite.current_animation)
        if not frames:
            return None
        return frames[self._loaded_sprite.current_frame]

    def _take_pixels_of_the_frame(self: Self, *, frame: SpriteFrame | None) -> None:
        """Fill the pixels and their size from a loaded frame (none: the empty sprite, 0x0).

        Args:
            frame: The loaded sprite's current frame, or None for a file with no frames.

        """
        if frame is None:
            self.pixels = []
            self.pixels_across = self.pixels_tall = 0
            return
        self.pixels = list(frame.read_only_pixels)
        (self.pixels_across, self.pixels_tall) = frame.get_size()

    @staticmethod
    def _raise_animated_sprite_error(filename: str) -> None:
        """Raise an error for animated sprite files.

        Raises:
            ValueError: Always raised to indicate an animated sprite was loaded incorrectly.

        """
        raise ValueError(
            _ERR_ANIMATED_SPRITE_USE_CORRECT_CLASS.format(filename=filename),
        )

    def _load_static_only(self: Self, filename: str) -> tuple[pygame.Surface, pygame.Rect, str]:
        """Load a static sprite from a Bitmappy config file (legacy method).

        Returns:
            tuple[pygame.Surface, pygame.Rect, str]: The result.

        Raises:
            ValueError: If the file format is not supported.

        """
        self.log.debug('=== Starting static-only load from %s ===', filename)

        # Detect file format and handle accordingly
        from .factory import SpriteFactory

        file_format = SpriteFactory.detect_file_format(filename)

        if file_format == 'toml':
            return self._load_static_toml(filename)
        raise ValueError(
            _ERR_UNSUPPORTED_FORMAT_TOML_ONLY.format(file_format=file_format),
        )

    def _load_static_toml(self: Self, filename: str) -> tuple[pygame.Surface, pygame.Rect, str]:
        """Load a static sprite from a TOML file.

        Returns:
            tuple[pygame.Surface, pygame.Rect, str]: The result.

        """
        # Read the raw file content first
        raw_content = Path(filename).read_text(encoding='utf-8')
        # The size, never the text: pytest keeps every record it captures
        self.log.debug('Read %s (%s characters)', filename, len(raw_content))

        # Parse TOML, then check every value once (sprite_file_schema.py)
        data = self._document_repaired_on_load(text=raw_content, filename=filename)
        self.log.debug('TOML data keys: %s', list(data.keys()))
        validate_sprite_file(data=data, source_name=filename)

        try:
            (image, rect, name) = self._static_sprite_from_toml_data(data=data)
        except Exception:
            self.log.exception('Error in TOML load')
            raise

        # Return the successfully loaded sprite data
        return (image, rect, name)

    def _parse_static_toml_data(
        self: Self,
        data: dict[str, Any],
    ) -> tuple[str, list[str], dict[str, Any]]:
        """Read a static sprite's name, pixel rows and color map from parsed TOML.

        Shared by _load_static_toml and _inflate_toml. A missing sprite name or pixels, or a
        color's missing channel, raises KeyError.

        Args:
            data: The parsed TOML document.

        Returns:
            tuple[str, list[str], dict[str, Any]]: The sprite name, its non-empty pixel rows
                (stripped) and the map of each color character to its (red, green, blue).

        """
        name = data['sprite']['name']
        self.log.debug('Sprite name: %s', name)

        # Get pixel data
        pixel_text = str(data['sprite']['pixels'])
        self.log.debug('Pixel text: %s characters', len(pixel_text))

        # The engine's one pixel-row rule (normalize_pixel_rows), so this fallback draws what
        # AnimatedSprite draws: rows padded with transparent pixels to the longest
        palette_glyphs = [str(color_key) for color_key in data.get('colors', {})]
        normalized = normalize_pixel_rows(pixel_text, palette_glyphs)
        if normalized.repairs:
            self.log.warning('%s: pixel rows repaired: %s', name, '; '.join(normalized.repairs))
        rows = list(normalized.rows)
        self.log.debug('Total rows processed: %s', len(rows))

        # Get color definitions (the load's key repair always declares [colors])
        color_map: dict[str, Any] = {}
        for color_key, color_data in data['colors'].items():
            red = color_data['red']
            green = color_data['green']
            blue = color_data['blue']
            if color_key == PADDING_GLYPH:
                # normalize_pixel_rows pads with it, so it can't be a color
                continue
            # Alpha kept: since version 2 only alpha 0 hides, so the key (alpha 0) must stay
            # the key and opaque magenta a color
            color_map[str(color_key)] = (
                (red, green, blue, color_data['alpha'])
                if 'alpha' in color_data
                else (red, green, blue)
            )
            self.log.debug(
                "Color map entry: '%s' -> RGB(%s, %s, %s)",
                color_key,
                red,
                green,
                blue,
            )

        # A padded pixel draws as the transparency key, as in AnimatedSprite
        color_map[PADDING_GLYPH] = TRANSPARENCY_KEY_COLOR
        self.log.debug('Total colors in map: %s', len(color_map))
        return (str(name), rows, color_map)

    def _document_repaired_on_load(self: Self, *, text: str, filename: str) -> dict[str, Any]:
        """Parse a sprite's text, repairing what AnimatedSprite's load repairs, and log it.

        The repairs are the one reader's (``sprite_toml.parse_sprite_toml_with_repairs``: a key
        given twice, a color written as one string or list; ``transparency_key_repairs``: a
        missing or wrong key). Pixel rows are repaired where they are drawn.

        Returns:
            The document, repaired.

        """
        data, text_repairs, color_repairs = parse_sprite_toml_with_repairs(
            text=text, source_name=filename
        )
        repaired, key_repairs = transparency_key_repairs(document=data)
        repairs = text_repairs + color_repairs + key_repairs
        if repairs:
            self.log.warning('%s: repaired on load: %s', filename, '; '.join(repairs))
        return repaired

    def _static_sprite_from_toml_data(
        self: Self,
        data: dict[str, Any],
    ) -> tuple[pygame.Surface, pygame.Rect, str]:
        """Build a static sprite's image and rect from parsed TOML (the body of _load_static_toml).

        Args:
            data: The parsed TOML document.

        Returns:
            tuple[pygame.Surface, pygame.Rect, str]: The sprite's image, rect and name.

        """
        (name, rows, color_map) = self._parse_static_toml_data(data=data)

        # Calculate dimensions
        width = len(rows[0]) if rows else 0
        height = len(rows)
        self.log.debug('Calculated dimensions: %sx%s', width, height)

        # Create image and rect
        self.log.debug('Creating image and rect...')
        (image, rect) = self.inflate(
            width=width,
            height=height,
            pixels=rows,
            color_map=color_map,
        )
        self.log.debug('Created image size: %s', image.get_size())
        self.log.debug('Created rect: %s', rect)
        return (image, rect, name)

    @classmethod
    def inflate(
        cls: Any,
        width: int,
        height: int,
        pixels: list[str],
        color_map: Mapping[str, Any],
    ) -> tuple[pygame.Surface, pygame.Rect]:
        """Inflate a sprite from a list of pixels.

        A pixel character missing from the color map draws as the transparency key (transparent),
        with a warning (BUGS.md #178 item 2; see _glyph_colors). The image has per-pixel alpha, so
        only alpha 0 hides (sprite format version 2).

        Args:
            width: the width of the sprite.
            height: the height of the sprite.
            pixels: the list of pixels.
            color_map: the color map.

        Returns:
            A tuple containing the sprite's image and rect.

        """
        # Keep convert_alpha()'s result: the converted copy is in the display's format (#178.1)
        # One array write, the color map read once per distinct glyph; a pixel no row reaches is
        # transparent black, as in a new surface
        _warn_unknown_glyphs(set(''.join(pixels)) - set(color_map))
        image = create_alpha_surface(
            width, height, pixels, color_map, unreached=(0, 0, 0, 0)
        ).convert_alpha()

        return (image, image.get_rect())

    def save(
        self: Self,
        filename: str,
        file_format: str = DEFAULT_FILE_FORMAT,
        *,
        version: int = CURRENT_SPRITE_FORMAT_VERSION,
    ) -> None:
        """Save a sprite to a file using the factory for backwards compatibility.

        The save is ``AnimatedSprite.save`` of the sprite the file loaded as, with the current
        pixels in its current frame (or a one-frame sprite of the pixels when no file was
        loaded): see ``_write_static_toml``. ``version`` is the format version written.
        """
        self.log.debug('Starting save in %s format to %s', file_format, filename)

        # Use the factory to save the sprite
        from .factory import SpriteFactory

        SpriteFactory.save_sprite(
            sprite=self, filename=filename, file_format=file_format, version=version
        )

        self.log.debug('Successfully saved to %s', filename)

    def _save(
        self: Self,
        filename: str,
        file_format: str = DEFAULT_FILE_FORMAT,
        *,
        version: int = CURRENT_SPRITE_FORMAT_VERSION,
    ) -> None:
        """Save static sprite to file."""
        self._save_static_only(filename, file_format, version=version)

    def _load(self: Self, filename: str) -> tuple[pygame.Surface, pygame.Rect, str]:
        """Load static sprite from file.

        Returns:
            tuple[pygame.Surface, pygame.Rect, str]: The result.

        """
        return self._load_static_only(filename)

    def _save_static_only(
        self: Self,
        filename: str,
        file_format: str = DEFAULT_FILE_FORMAT,
        *,
        version: int = CURRENT_SPRITE_FORMAT_VERSION,
    ) -> None:
        """Save a static sprite to a file (legacy method).

        Currently only supports TOML format. To add new formats:
        1. Add format detection in SpriteFactory.detect_file_format()
        2. Add save logic to AnimatedSprite.save, which every save goes through, and let the
           format past _write_static_toml's check
        3. Add load methods in _load_static_only()
        4. Update tests
        See LOADER_README.md for detailed implementation guide.
        """
        try:
            self._write_static_toml(filename=filename, file_format=file_format, version=version)
        except Exception:
            self.log.exception('Error in save')
            raise

    def _write_static_toml(
        self: Self,
        filename: str,
        file_format: str,
        *,
        version: int = CURRENT_SPRITE_FORMAT_VERSION,
    ) -> None:
        """Save the sprite through the engine's one writer (the body of _save_static_only).

        The pixels go into the loaded sprite's current frame, or into a one-frame sprite of their
        own when no file was loaded, and that sprite saves: ``AnimatedSprite.save`` (the header,
        the file's comments, glyphs and alpha, a whole-or-nothing write) is the only writer.

        Args:
            filename: The file to write.
            file_format: The format; only TOML is supported.
            version: The sprite format version written.

        """
        self.log.debug('Starting static-only save in %s format to %s', file_format, filename)
        if file_format != 'toml':
            self._raise_unsupported_format_error(file_format)
        self._sprite_to_save().save(filename, file_format, version=version)

    def _sprite_to_save(self: Self) -> AnimatedSprite:
        """Return the sprite a save writes: the loaded one, or one built from the pixels.

        Returns:
            The sprite, holding the current pixels and name.

        Raises:
            ValueError: If the pixels don't fill pixels_across x pixels_tall (padding or
                cutting them would save a different sprite).

        """
        from .animated import AnimatedSprite
        from .frame import SpriteFrame

        size = (int(self.pixels_across), int(self.pixels_tall))
        if len(self.pixels) != size[0] * size[1]:
            message = (
                f'{self.name}: {len(self.pixels)} pixels for a {size[0]}x{size[1]} sprite; '
                'refusing to save a different sprite'
            )
            raise ValueError(message)
        frame = self._loaded_frame_or_none()
        if frame is not None:
            sprite = cast('AnimatedSprite', self._loaded_sprite)
            if frame.get_size() != size:
                # Resized: the same frame, so its interval and the file's other frames stay
                frame.image = pygame.Surface(size, pygame.SRCALPHA)
            if list(frame.read_only_pixels) != self.pixels:
                frame.set_pixel_data(self.pixels)
        elif self._loaded_sprite is not None and size == (0, 0):
            # The empty sprite, still empty
            sprite = self._loaded_sprite
        else:
            # Pixels of their own: into the loaded empty sprite (keeping its text), or a new one
            sprite = self._loaded_sprite or AnimatedSprite(groups=None)
            new_frame = SpriteFrame(pygame.Surface(size, pygame.SRCALPHA))
            new_frame.set_pixel_data(self.pixels)
            # A still picture: nobody chose its animation's name, so it is saved as one
            animation_name = self.name or 'unnamed'
            sprite.unchosen_animation_name = animation_name
            sprite.add_animation(animation_name, [new_frame])
        sprite.name = self.name
        return sprite

    @staticmethod
    def _raise_unsupported_format_error(file_format: str) -> NoReturn:
        """Raise an error for unsupported file format.

        Raises:
            ValueError: Always raised to indicate an unsupported file format.

        """
        raise ValueError(_ERR_UNSUPPORTED_FORMAT.format(file_format=file_format))

    def _inflate_toml(self: Self, filename: str) -> dict[str, Any]:
        """Inflate a sprite from a TOML file.

        Args:
            filename: Path to the TOML file

        Returns:
            dict: Sprite data dictionary

        """
        # Read the raw file content first
        raw_content = Path(filename).read_text(encoding='utf-8')
        # The size, never the text: pytest keeps every record it captures
        self.log.debug('Read %s (%s characters)', filename, len(raw_content))

        # Parse TOML, then check every value once (sprite_file_schema.py)
        data = self._document_repaired_on_load(text=raw_content, filename=filename)
        self.log.debug('TOML data keys: %s', list(data.keys()))
        validate_sprite_file(data=data, source_name=filename)

        try:
            sprite_data = self._sprite_data_from_toml_data(data=data)
        except Exception:
            self.log.exception('Error in TOML inflate')
            raise

        return sprite_data

    def _sprite_data_from_toml_data(self: Self, data: dict[str, Any]) -> dict[str, Any]:
        """Convert parsed TOML to sprite data (the body of _inflate_toml).

        Args:
            data: The parsed TOML document.

        Returns:
            dict: Sprite data dictionary (pixels, width, height and name).

        """
        (name, rows, color_map) = self._parse_static_toml_data(data=data)

        # Calculate dimensions
        width = len(rows[0]) if rows else 0
        height = len(rows)
        self.log.debug('Calculated dimensions: %sx%s', width, height)

        # Convert rows to pixels
        pixels: list[tuple[int, int, int]] = [
            color for row_colors in _glyph_colors(rows, color_map) for color in row_colors
        ]

        return {'pixels': pixels, 'width': width, 'height': height, 'name': name}

    def inflate_from_file(self: Self, filename: str) -> dict[str, Any]:
        """Inflate a sprite from a file.

        Args:
            filename: Path to the sprite file

        Returns:
            dict: Sprite data dictionary

        Raises:
            ValueError: If the file format is not supported.

        """
        # Detect file format and handle accordingly
        from .factory import SpriteFactory

        file_format = SpriteFactory.detect_file_format(filename)

        if file_format == 'toml':
            return self._inflate_toml(filename)
        raise ValueError(_ERR_UNSUPPORTED_FORMAT.format(file_format=file_format))

    @override
    def on_left_mouse_drag_event(
        self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a left mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_middle_mouse_drag_event(
        self: Self,
        event: MouseMotionEvent,
        trigger: MouseButtonEvent,
    ) -> None:
        """Handle a middle mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_right_mouse_drag_event(
        self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a right mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_left_mouse_drop_event(
        self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a left mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug(
            '%s: Left Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger
        )

    @override
    def on_middle_mouse_drop_event(
        self: Self,
        event: MouseButtonEvent,
        trigger: MouseButtonEvent,
    ) -> None:
        """Handle a middle mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug(
            '%s: Middle Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger
        )

    @override
    def on_right_mouse_drop_event(
        self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent
    ) -> None:
        """Handle a right mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug(
            '%s: Right Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger
        )

    @override
    def on_mouse_drag_event(self: Self, event: MouseMotionEvent, trigger: MouseButtonEvent) -> None:
        """Handle a mouse drag event.

        Args:
            event (MouseMotionEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drag.

        """
        # Not logged: a drag arrives with every mouse motion while a button is held, so a log
        # line here would run every frame of a drag and drown out useful debug output.

    @override
    def on_mouse_drop_event(self: Self, event: MouseButtonEvent, trigger: MouseButtonEvent) -> None:
        """Handle a mouse drop event.

        Args:
            event (MouseButtonEvent): The event to handle.
            trigger (MouseButtonEvent): The event that triggered the drop.

        """
        self.log.debug('%s: Mouse Drop Event: %s @ %s for %s', type(self), event, self, trigger)

    @override
    def on_mouse_wheel_event(self: Self, event: MouseWheelEvent) -> None:
        """Handle a mouse wheel event.

        Args:
            event (MouseWheelEvent): The event to handle.

        """
        self.log.debug('%s: Mouse Wheel Event: %s @ %s', type(self), event, self)

    @override
    def on_mouse_chord_down_event(
        self: Self,
        event: HashableEvent,
        keys: list[int] | None = None,
    ) -> None:
        """Handle a mouse chord down event.

        Args:
            event (HashableEvent): The event to handle.
            keys (list[int] | None): The keys that were pressed.

        """
        self.log.debug('%s: Mouse Chord Down Event: %s @ %s for %s', type(self), event, self, keys)

    @override
    def on_mouse_chord_up_event(
        self: Self,
        event: HashableEvent,
        keys: list[int] | None = None,
    ) -> None:
        """Handle a mouse chord up event.

        Args:
            event (HashableEvent): The event to handle.
            keys (list[int] | None): The keys that were pressed.

        """
        self.log.debug('%s: Mouse Chord Up Event: %s @ %s for %s', type(self), event, self, keys)

    def _render_animated_str(self: Self, toml_data: dict[str, Any]) -> str:
        """Render an animated sprite's TOML data to a colorized ASCII string.

        Args:
            toml_data: Parsed TOML data containing animation and colors sections.

        Returns:
            str: Colorized representation of all animation frames.

        """
        from glitchygames.tools.ascii_renderer import ASCIIRenderer

        output_lines: list[str] = []

        # Show sprite header once
        if 'sprite' in toml_data and 'name' in toml_data['sprite']:
            output_lines.extend((
                '[sprite]',
                f'name = "{toml_data["sprite"]["name"]}"',
                '',
            ))

        # Show all animations and frames
        animations: list[dict[str, Any]] = list(toml_data['animation'])
        for anim_idx, animation in enumerate(animations):
            namespace: str = animation.get('namespace', f'animation_{anim_idx}')
            output_lines.extend((
                f'# Namespace: {namespace}',
                '',
            ))

            if 'frame' not in animation:
                output_lines.extend(('# No frames found in this animation', ''))
                continue

            frames: list[dict[str, Any]] = list(animation['frame'])
            for frame_idx, frame in enumerate(frames):
                output_lines.append(f'# Frame {frame_idx}:')

                if 'pixels' not in frame:
                    output_lines.extend(('# No pixels data in this frame', ''))
                    continue

                # Create a temporary sprite data for this frame
                frame_data: dict[str, Any] = {
                    'sprite': {
                        'name': toml_data.get('sprite', {}).get('name', 'unnamed'),
                        'pixels': frame['pixels'],
                    },
                    'colors': toml_data.get('colors', {}),
                }

                # Render this frame with colorized output
                renderer = ASCIIRenderer()
                frame_result = renderer.render_sprite(frame_data)
                output_lines.extend((frame_result, ''))

        return '\n'.join(output_lines)

    @override
    def __str__(self: Self) -> str:
        """Return a colorized ASCII representation of the sprite.

        Returns:
            str: Colorized TOML representation of the sprite with all frames

        """
        if not self.filename:
            return f'{type(self)} "{self.name}" (no file loaded)'

        try:
            return self._render_file_str(filename=self.filename)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            # Fallback to basic representation if rendering fails
            return f'{type(self)} "{self.name}" (error rendering: {e})'

    def _render_file_str(self: Self, filename: str) -> str:
        """Render a sprite file's TOML as a colorized ASCII string (the body of __str__).

        Args:
            filename: The sprite file to render.

        Returns:
            str: Colorized representation of the sprite (every frame, if animated).

        """
        # Import here to avoid circular imports
        from glitchygames.tools.ascii_renderer import ASCIIRenderer

        # Load TOML data from file
        toml_data = parse_sprite_toml(
            text=Path(filename).read_text(encoding='utf-8'), source_name=filename
        )

        # Check if it's an animated sprite and show all frames
        if 'animation' in toml_data and len(toml_data['animation']) > 0:
            return self._render_animated_str(toml_data)
        # Static sprite - show normally
        renderer = ASCIIRenderer()
        return renderer.render_sprite(toml_data)


# Each engine context's singleton instances, keyed by the exact class constructed
# (glitchygames.engine_context; audit C15): a game in another context never gets this context's
# singletons, and a subclass never gets its base's instance
SINGLETONS_SLOT: ContextSlot[dict[type, object]] = ContextSlot(
    name='glitchygames.sprites.bitmappy_sprite.singletons',
    factory=dict,
    capture=capture_dict_items,
)


class Singleton:
    """A generic singleton class."""

    # Per-instance values are assigned in __new__; these immutable class-level defaults only
    # exist so the attributes are declared and initialized for type checkers.
    args: tuple[object, ...] = ()
    kwargs: Mapping[str, object] = MappingProxyType({})

    def __new__(cls, *args: object, **kwargs: object) -> Self:
        """Create a new instance of the Singleton.

        Args:
            *args: The arguments to pass to the constructor.
            **kwargs: The keyword arguments to pass to the constructor.

        Returns:
            Singleton: The instance of the Singleton.

        """
        # Keyed by the exact class constructed, so a subclass never receives its base's instance;
        # the isinstance check (rather than "is None") narrows the stored instance to Self.
        singletons = current_context().value(slot=SINGLETONS_SLOT)
        instance = singletons.get(cls)
        if not isinstance(instance, cls):
            instance = object.__new__(cls)
            singletons[cls] = instance
        instance.args = args
        instance.kwargs = kwargs
        return instance


# This is a root class for sprites that should be singletons, like
#  MousePointer class.
class SingletonBitmappySprite(BitmappySprite):
    """A singleton class for handling singleton sprites, like mouse pointers."""

    def __new__(cls, *_args: Any, **_kwargs: Any) -> Self:
        """Create a new instance of the SingletonBitmappySprite.

        Returns:
            SingletonBitmappySprite: The instance of the SingletonBitmappySprite.

        """
        # See Singleton.__new__ for why this is an isinstance check rather than "is None".
        singletons = current_context().value(slot=SINGLETONS_SLOT)
        instance = singletons.get(cls)
        if not isinstance(instance, cls):
            instance = object.__new__(cls)
            singletons[cls] = instance
        return instance

    def __init__(  # ruff: ignore[too-many-arguments]
        self: Self,
        x: int = 0,
        y: int = 0,
        width: int = 32,
        height: int = 32,
        *,
        name: str | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the SingletonBitmappySprite.

        Args:
            x (int): The x coordinate of the sprite.
            y (int): The y coordinate of the sprite.
            width (int): The width of the sprite.
            height (int): The height of the sprite.
            name (str): The name of the sprite.
            groups (pygame.sprite.LayeredDirty[Any]): The sprite groups.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(x=x, y=y, width=width, height=height, name=name, groups=groups)


# This is a root class for focusable sprites that should be singletons, like
# the MenuBar class.
class FocusableSingletonBitmappySprite(BitmappySprite):
    """A singleton class for handling all of the focusable sprite behaviors."""

    def __new__(cls, *_args: Any, **_kwargs: Any) -> Self:
        """Create a new instance of the FocusableSingletonBitmappySprite.

        Returns:
            FocusableSingletonBitmappySprite: The instance.

        """
        # See Singleton.__new__ for why this is an isinstance check rather than "is None".
        singletons = current_context().value(slot=SINGLETONS_SLOT)
        instance = singletons.get(cls)
        if not isinstance(instance, cls):
            instance = object.__new__(cls)
            singletons[cls] = instance
        return instance

    def __init__(  # ruff: ignore[too-many-arguments]
        self: Self,
        x: float = 0,
        y: float = 0,
        width: float = 32,
        height: float = 32,
        *,
        name: str | None = None,
        groups: pygame.sprite.LayeredDirty[Any] | None = None,
    ) -> None:
        """Initialize the FocusableSingletonBitmappySprite.

        Args:
            x (int | float): The x coordinate of the sprite.
            y (int | float): The y coordinate of the sprite.
            width (int): The width of the sprite.
            height (int): The height of the sprite.
            name (str): The name of the sprite.
            groups (pygame.sprite.LayeredDirty[Any]): The sprite groups.

        """
        if groups is None:
            groups = pygame.sprite.LayeredDirty()

        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            focusable=True,
            groups=groups,
        )


# Add helper methods to BitmappySprite for AI training data extraction
# Add methods to BitmappySprite class
