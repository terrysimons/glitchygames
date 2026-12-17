"""File I/O operations for the Bitmappy editor.

Handles drag-and-drop file loading, PNG-to-TOML conversion, and sprite loading
into the canvas. Extracted from BitmapEditorScene to reduce class complexity.

A picture is converted in a temporary folder outside the player's folders and opened as a sprite
no file holds yet, so nothing is written beside it: the conversion used to be written beside the
picture as ``<name>.toml``, replacing a sprite of that name
(bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md).
"""

from __future__ import annotations

import contextlib
import logging
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pygame

from glitchygames.input.state import current_input
from glitchygames.output_files import write_text_whole
from glitchygames.sprites.sprite_text import surface_rgba_pixels

from .constants import PNG_CONVERSION_FAILED_MESSAGE
from .toml_processing import sprite_text_from_pixels

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

    from glitchygames import events
    from glitchygames.sprites.animated import SpriteFrame

    from .protocols import DropTarget, FileIOCanvas, FileIOEditorContext, LoadingCanvas


# Module-level, so its handler is added once: added in __init__, each instance added another
# to the one shared logger, never removed (3,545 over Bitmappy's tests, 2026-11-23)
FILE_IO_LOG = logging.getLogger('game.tools.bitmappy.file_io')
FILE_IO_LOG.addHandler(logging.NullHandler())


class FileIOManager:
    """Manages file I/O operations for the Bitmappy editor.

    Handles drag-and-drop file events, PNG-to-TOML conversion, and loading
    sprites into the editor canvas. Operates on editor state via the editor
    reference passed at construction time.
    """

    def __init__(self, editor: FileIOEditorContext) -> None:
        """Initialize the FileIOManager.

        Args:
            editor: The editor context providing access to shared state.

        """
        self.editor = editor
        self.log = FILE_IO_LOG

    def _canvas(self) -> FileIOCanvas | None:
        """Return the editor's canvas, or None while the editor is being built.

        Returns:
            The canvas, or None.

        """
        return self.editor.canvas

    def _film_strip_sprites(self) -> Mapping[str, DropTarget]:
        """Return the editor's film strips by animation name (empty before any is made).

        Returns:
            The film strips by animation name.

        """
        return self.editor.film_strip_sprites

    # ──────────────────────────────────────────────────────────────────────
    # Drop event handling
    # ──────────────────────────────────────────────────────────────────────

    def on_drop_file_event(self, event: events.DropFileEvent) -> None:
        """Handle drop file event.

        Args:
            event: The pygame event containing the dropped file information.

        """
        # Get the file path from the event
        file_path = event.file
        self.log.info('File dropped: %s', file_path)

        # Get file size
        try:
            file_size = Path(file_path).stat().st_size
            self.log.info('File size: %s bytes', file_size)
        except OSError as error:
            self.log.exception('Could not get file size')
            self._report_load_failure(file_name=file_path, error=error)
            return

        # First, check if any film strip sprites can handle the drop
        if self._try_film_strip_drop(event):
            return

        # If no film strip handled it, check if drop is on the canvas
        self._try_canvas_drop(file_path)

    def _try_film_strip_drop(self, event: events.DropFileEvent) -> bool:
        """Try to handle a file drop via film strip sprites.

        Args:
            event: The pygame event containing the dropped file information.

        Returns:
            True if a film strip handled the drop, False otherwise.

        """
        for strip_name, film_strip_sprite in self._film_strip_sprites().items():
            try:
                if film_strip_sprite.on_drop_file_event(event):
                    self.log.info("Film strip '%s' handled the drop", strip_name)
                    return True
            except AttributeError, TypeError, ValueError, OSError, pygame.error:
                self.log.exception('Error in film strip drop handler')
                continue
        return False

    def _try_canvas_drop(self, file_path: str) -> None:
        """Try to handle a file drop on the canvas.

        Args:
            file_path: Path to the dropped file.

        """
        # Get current mouse position since drop events don't include position
        mouse_position = current_input().mouse_position
        canvas = self._canvas()
        if not (
            canvas is not None
            and canvas.rect is not None
            and canvas.rect.collidepoint(mouse_position)
        ):
            self.log.info('Drop not on canvas or film strip - ignoring drop at %s', mouse_position)
            return

        self.log.info('Drop detected on canvas at %s', mouse_position)
        if file_path.lower().endswith(('.png', '.toml')):
            # The canvas opens it as Load does: a picture is converted there, in a temporary
            # file, and opens unsaved (one path for every way a picture arrives)
            self.log.info('Sprite file or picture dropped - loading it')
            self._load_converted_sprite(file_path, dropped_file=file_path)
        else:
            self.log.info('Unsupported file type dropped on canvas: %s', file_path)

    # ──────────────────────────────────────────────────────────────────────
    # PNG-to-TOML conversion pipeline
    # ──────────────────────────────────────────────────────────────────────

    @contextlib.contextmanager
    def converted_picture(self, file_path: str) -> Generator[str]:
        """Convert a picture to our sprite format in a temporary folder, removed afterwards.

        The folder is outside the player's folders (Python's temporary folder), so opening a
        picture writes nothing beside it; it is removed on leaving the ``with``, whether the
        load in it worked or raised.

        Args:
            file_path: The picture.

        Yields:
            str: The converted sprite file's path, readable until the ``with`` ends.

        Raises:
            ValueError: The picture could not be converted (the conversion logged why).

        """
        with tempfile.TemporaryDirectory(prefix='bitmappy-picture-') as folder:
            converted_path = self.convert_png_to_bitmappy(
                file_path, destination_folder=Path(folder)
            )
            if converted_path is None:
                raise ValueError(PNG_CONVERSION_FAILED_MESSAGE)
            yield converted_path

    def convert_png_to_bitmappy(self, file_path: str, *, destination_folder: Path) -> str | None:
        """Convert a PNG file to bitmappy TOML format.

        Args:
            file_path: Path to the PNG file to convert.
            destination_folder: The folder the converted file is written in, as
                ``<picture name>.toml``; never the picture's own folder, whose sprite of that
                name it would replace (``converted_picture`` gives a temporary one).

        Returns:
            Path to the converted TOML file, or None if conversion failed.

        """
        # A dropped file may be any PNG: a failed conversion is logged, never raised
        try:
            output_path = self._write_toml_from_png(
                file_path, destination_folder=destination_folder
            )
        except OSError, ValueError, TypeError, AttributeError, pygame.error:
            self.log.exception('Error converting PNG to bitmappy format')
            return None

        self.log.info('Successfully converted PNG to bitmappy format: %s', output_path)
        return output_path

    def _write_toml_from_png(self, file_path: str, *, destination_folder: Path) -> str:
        """Convert a PNG file to a bitmappy TOML file in the destination folder.

        Every pixel keeps its color and alpha; only an alpha-0 pixel becomes the transparency
        key (sprite format version 2), so an opaque magenta pixel stays visible magenta.

        Args:
            file_path: Path to the PNG file to convert.
            destination_folder: The folder the TOML file is written in.

        Returns:
            Path to the written TOML file.

        """
        image, width, height = self._load_and_resize_png(file_path)
        # The engine's row-major reader, as a PNG dropped on the film strip is read
        pixels = surface_rgba_pixels(surface=image)
        transparent_pixels = sum(1 for pixel in pixels if pixel[3] == 0)
        if transparent_pixels:
            self.log.info(
                'Found %s transparent pixels (alpha 0), mapped to the transparency key',
                transparent_pixels,
            )

        toml_content = sprite_text_from_pixels(
            pixels,
            width=width,
            height=height,
            name=f'imported_from_{Path(file_path).stem}',
            log=self.log,
        )
        output_path = self._save_and_validate_toml(
            file_path, toml_content, destination_folder=destination_folder
        )

        return str(output_path)

    def _load_and_resize_png(self, file_path: str) -> tuple[pygame.Surface, int, int]:
        """Load a PNG image, with its alpha, and resize it to match the canvas size.

        Args:
            file_path: Path to the PNG file.

        Returns:
            Tuple of (image surface, width, height).

        """
        self.log.info('Loading PNG image: %s', file_path)
        image = pygame.image.load(file_path)
        width, height = image.get_size()
        self.log.info('Image dimensions: %sx%s', width, height)

        # Get current canvas size for resizing
        canvas_width, canvas_height = 32, 32  # Default fallback
        canvas = self._canvas()
        if canvas is not None:
            canvas_width = canvas.pixels_across
            canvas_height = canvas.pixels_tall
            self.log.info('Using current canvas size: %sx%s', canvas_width, canvas_height)
        else:
            self.log.info('No canvas found, using default size: 32x32')

        # Check if image needs resizing to match canvas size (scaling keeps each pixel's alpha)
        if width != canvas_width or height != canvas_height:
            self.log.info(
                'Resizing image from %sx%s to %sx%s to match canvas',
                width,
                height,
                canvas_width,
                canvas_height,
            )
            image = pygame.transform.scale(image, (canvas_width, canvas_height))
            width, height = canvas_width, canvas_height
            self.log.info('Resized image to %sx%s', width, height)

        return image, width, height

    # ──────────────────────────────────────────────────────────────────────
    # TOML saving and validation
    # ──────────────────────────────────────────────────────────────────────

    def _save_and_validate_toml(
        self, file_path: str, toml_content: str, *, destination_folder: Path
    ) -> Path:
        """Save the TOML content to a file and validate its structure.

        Args:
            file_path: Original PNG file path (its name, with ``.toml``, names the output).
            toml_content: The complete TOML content string.
            destination_folder: The folder the TOML file is written in.

        Returns:
            The output path of the saved TOML file.

        """
        output_path = destination_folder / f'{Path(file_path).stem}.toml'
        # Whole or nothing: a stopped save leaves the earlier file
        # (bugs/2026-11-21-sprite-saves-are-not-atomic.md)
        write_text_whole(destination=output_path, text=toml_content)

        self.log.info('Validating generated TOML file...')
        self._validate_toml_content(output_path)

        return output_path

    def _validate_toml_content(self, output_path: Path) -> None:
        """Validate that a generated TOML file has required sections.

        Args:
            output_path: Path to the TOML file to validate.

        Raises:
            ValueError: If the TOML file is missing required sections.

        """
        content = output_path.read_text(encoding='utf-8')

        if '[sprite]' not in content:
            self.log.error('TOML file missing [sprite] section!')
            msg = 'Generated TOML file has no [sprite] section'
            raise ValueError(msg)

        if '[colors]' not in content:
            self.log.error('TOML file missing [colors] section!')
            msg = 'Generated TOML file has no [colors] section'
            raise ValueError(msg)

        color_count = content.count('[colors."')
        if color_count == 0:
            self.log.error('TOML file has no color definitions!')
            msg = 'Generated TOML file has no color definitions'
            raise ValueError(msg)

        self.log.info('TOML validation passed: %s colors defined', color_count)

    # ──────────────────────────────────────────────────────────────────────
    # Sprite loading into canvas
    # ──────────────────────────────────────────────────────────────────────

    def _load_converted_sprite(self, toml_path: str, *, dropped_file: str) -> None:
        """Load a dropped sprite file or picture into the editor (the canvas converts a picture).

        Args:
            toml_path: The file to load: a sprite file, or a picture.
            dropped_file: The file the player dropped, named when the load fails.

        """
        # A dropped file is a load boundary: a failed load is logged and shown, never raised
        try:
            self._load_toml_into_canvas(toml_path)
        except (
            OSError,
            ValueError,
            AttributeError,
            TypeError,
            KeyError,
            pygame.error,
        ) as error:
            self.log.exception('Error loading converted sprite into editor')
            self._report_load_failure(file_name=dropped_file, error=error)

    def _report_load_failure(self, *, file_name: str, error: Exception) -> None:
        """Show the player a dropped file that could not be loaded (the caller has logged it).

        Through the canvas's ``report_load_failure``, the one reporter of a failed load
        (bugs/2026-12-13-browser-failed-file-open-is-silent.md); it used to be logged only.

        Args:
            file_name: The dropped file.
            error: Why it could not be loaded.

        """
        canvas = self._canvas()
        if canvas is not None:
            canvas.report_load_failure(file_name=file_name, error=error)

    def _load_toml_into_canvas(self, toml_path: str) -> None:
        """Load a TOML sprite into the editor's canvas sprite, if there is one.

        Args:
            toml_path: Path to the TOML file.

        """
        self.log.info('=== STARTING _load_converted_sprite ===')
        # The editor's canvas is the sprite that loads files (it was found by scanning the
        # scene's sprites for an on_load_file_event; the canvas is the only one that has it)
        canvas_sprite = self._canvas()

        if canvas_sprite is None:
            self.log.warning('Could not find canvas sprite to load converted file')
            return

        self._load_sprite_into_canvas(canvas_sprite, toml_path)
        self._transfer_loaded_sprite_pixels(canvas_sprite)
        self._finalize_sprite_load(canvas_sprite)

    def _load_sprite_into_canvas(self, canvas_sprite: LoadingCanvas, toml_path: str) -> None:
        """Load a TOML sprite file into the canvas sprite.

        Args:
            canvas_sprite: The canvas sprite to load into.
            toml_path: Path to the TOML file.

        """
        self.log.info('Loading converted sprite: %s', toml_path)
        self.log.info('Found canvas sprite: %s', type(canvas_sprite))

        # The canvas's load handler takes the file itself, as it takes an event naming it
        self.log.info('Calling on_load_file_event...')
        canvas_sprite.on_load_file_event(toml_path)
        self.log.info('on_load_file_event completed')

        # Update border thickness after loading (in case canvas was resized)
        self.log.info('Updating border thickness after sprite load...')
        canvas_sprite._update_border_thickness()  # type: ignore[reportPrivateUsage]

        # Force a complete redraw to apply the new border settings
        self.log.info('Forcing canvas redraw with new border settings...')
        canvas_sprite.request_redraw()

    def _transfer_loaded_sprite_pixels(self, canvas_sprite: LoadingCanvas) -> None:
        """Transfer pixel data from a loaded animated sprite to the canvas.

        Args:
            canvas_sprite: The canvas sprite containing the loaded animation.

        """
        self.log.info('Canvas sprite type: %s', type(canvas_sprite))
        animated_sprite = canvas_sprite.animated_sprite
        if animated_sprite is None:
            return

        self.log.info('Animated sprite loaded: %s', animated_sprite)
        loaded_animations = animated_sprite.animations
        animations = list(loaded_animations.keys())
        self.log.info('Animations: %s', animations)
        if not animations:
            return

        first_anim = animations[0]
        frames = loaded_animations[first_anim]
        self.log.info("First animation '%s' has %s frames", first_anim, len(frames))
        if not frames:
            return

        first_frame = frames[0]
        self.log.info('First frame size: %s', first_frame.get_size())
        self._apply_frame_pixels_to_canvas(canvas_sprite, first_frame)

    def _apply_frame_pixels_to_canvas(
        self,
        canvas_sprite: LoadingCanvas,
        first_frame: SpriteFrame,
    ) -> None:
        """Apply pixel data from a frame to the canvas.

        Args:
            canvas_sprite: The canvas sprite to update.
            first_frame: The first frame of the animation to extract pixels from.

        """
        self.log.info('Transferring pixel data from loaded sprite to canvas...')
        frame_surface = first_frame.image
        frame_width, frame_height = frame_surface.get_size()
        self.log.info('Frame surface size: %sx%s', frame_width, frame_height)

        # Convert the frame surface to pixel data
        pixel_data: list[tuple[int, ...]] = []
        for y in range(frame_height):
            for x in range(frame_width):
                # get_at gives all four components: a transparent pixel stays the key, magenta
                # at alpha 0, as the canvas holds it
                red, green, blue, alpha = frame_surface.get_at((x, y))
                pixel_data.append((red, green, blue, alpha))

        # Update canvas pixels
        canvas_sprite.pixels = pixel_data
        self.log.info('Transferred %s pixels to canvas', len(pixel_data))

        # Update mini view pixels too
        mini_view = canvas_sprite.mini_view
        if mini_view is not None:
            mini_view.pixels = pixel_data.copy()
            self.log.info('Updated mini view pixels')

    def _finalize_sprite_load(self, canvas_sprite: LoadingCanvas) -> None:
        """Finalize sprite loading by forcing redraws (the canvas load already set onion skinning).

        Args:
            canvas_sprite: The canvas sprite that was loaded.

        """
        # Force canvas redraw to show the new sprite
        self.log.info('Forcing canvas redraw after loading...')
        canvas_sprite.request_redraw()

        # Update mini view if it exists
        mini_view = canvas_sprite.mini_view
        if mini_view is not None:
            self.log.info('Updating mini view...')
            mini_view.pixels = canvas_sprite.pixels.copy()
            mini_view.dirty = 1
            mini_view.force_redraw()

        self.log.info('Converted sprite loaded successfully into editor')
