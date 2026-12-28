"""File I/O operations for the Bitmappy editor.

Handles drag-and-drop file loading, PNG-to-TOML conversion, and sprite loading
into the canvas. Extracted from BitmapEditorScene to reduce class complexity.

A picture is converted in memory and opened as a sprite no file holds yet: nothing is written
anywhere until the player saves. The conversion used to be written beside the picture as
``<name>.toml``, replacing a sprite of that name, and then in a temporary folder
(bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import pygame

from glitchygames.checks import required
from glitchygames.input.state import current_input
from glitchygames.sprites.sprite_text import surface_rgba_pixels

from .constants import PNG_CONVERSION_FAILED_MESSAGE
from .drop_answer import (
    CANVAS_EXTENSIONS,
    DropAnswer,
    DropOutcome,
    not_mine,
    refusal_of_a_kind,
    taken,
)
from .toml_processing import sprite_text_from_pixels

if TYPE_CHECKING:
    from collections.abc import Mapping

    from glitchygames import events
    from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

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
        """Return the editor's canvas: None only where the protocol allows it (a stand-in).

        The editor makes its canvas in its ``__init__``, before any event can reach it, and never
        takes it away, so a running editor never answers None (the pragma in
        ``_report_load_failure`` says so too). ``FileIOEditorContext`` allows None.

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

        # One answer per target (drop_answer.py): the first target that is not "not mine" ends the
        # drop. A refusal is shown to the player and goes no further, so no second target handles
        # a drop the first refused.
        answer = self._try_film_strip_drop(event)
        if not answer.ends_the_drop:
            answer = self._try_canvas_drop(file_path)
        if answer.outcome is DropOutcome.REFUSED:
            self._report_refused_drop(file_name=file_path, answer=answer)

    def _try_film_strip_drop(self, event: events.DropFileEvent) -> DropAnswer:
        """Ask each film strip in turn about the drop, until one says it is not "not mine".

        Args:
            event: The pygame event containing the dropped file information.

        Returns:
            DropAnswer: The first strip's answer that is taken or refused; not mine if no strip
            has the drop under the pointer.

        """
        for strip_name, film_strip_sprite in self._film_strip_sprites().items():
            try:
                answer = film_strip_sprite.on_drop_file_event(event)
            except AttributeError, TypeError, ValueError, OSError, pygame.error:
                self.log.exception('Error in film strip drop handler')
                continue
            if answer.ends_the_drop:
                self.log.info("Film strip '%s' answered the drop: %s", strip_name, answer.outcome)
                return answer
        return not_mine()

    def _try_canvas_drop(self, file_path: str) -> DropAnswer:
        """Take or refuse a file dropped on the canvas.

        Args:
            file_path: Path to the dropped file.

        Returns:
            DropAnswer: Not mine when the pointer is not over the canvas; refused when the file
            is of a kind the canvas does not take; taken once the load has been asked for (a load
            the canvas refuses is shown by the canvas itself).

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
            return not_mine()

        self.log.info('Drop detected on canvas at %s', mouse_position)
        if not file_path.lower().endswith(CANVAS_EXTENSIONS):
            self.log.info('Unsupported file type dropped on canvas: %s', file_path)
            return refusal_of_a_kind(
                target='the canvas',
                takes='sprite files and pictures',
                extensions=CANVAS_EXTENSIONS,
                file=file_path,
            )
        # The canvas opens it as Load does: a picture is converted there, in memory, and
        # opens with no file name (one path for every way a picture arrives)
        self.log.info('Sprite file or picture dropped - loading it')
        # The file is read first: one the canvas refuses shows only its error, never the replace
        # prompt. A good one over unsaved changes asks (the editor's replace prompt), and the
        # load runs once they say so with the sprite already read; a Cancel leaves the canvas as
        # it was
        read_sprite = self._read_dropped_file(canvas, file_path)
        if read_sprite is not None:
            self.editor.replace_content_after_asking(
                what=f'Loading {Path(file_path).name}',
                proceed=lambda: self._load_dropped_file(file_path, read_sprite=read_sprite),
            )
        return taken()

    def _report_refused_drop(self, *, file_name: str, answer: DropAnswer) -> None:
        """Show the player why a target refused the drop (the notice a failed load uses).

        Args:
            file_name: The dropped file.
            answer: The refusal: an error that stopped a load, or the reason in words.

        """
        if answer.error is not None:
            self._report_load_failure(file_name=file_name, error=answer.error)
            return
        # The editor makes its canvas in its __init__, before any event can reach it
        canvas = required(self._canvas(), what="the editor's canvas")
        canvas.report_refused_drop(file_name=file_name, reason=answer.reason)

    # ──────────────────────────────────────────────────────────────────────
    # PNG-to-TOML conversion pipeline
    # ──────────────────────────────────────────────────────────────────────

    def converted_picture(self, file_path: str) -> str:
        """Convert a picture to the text of a sprite file, in memory: nothing is written.

        Args:
            file_path: The picture.

        Returns:
            str: The sprite file's text.

        Raises:
            ValueError: The picture could not be converted (the conversion logged why).

        """
        sprite_text = self.convert_png_to_bitmappy(file_path)
        if sprite_text is None:
            raise ValueError(PNG_CONVERSION_FAILED_MESSAGE)
        return sprite_text

    def convert_png_to_bitmappy(self, file_path: str) -> str | None:
        """Convert a PNG file to the text of a bitmappy TOML sprite, in memory.

        Args:
            file_path: Path to the PNG file to convert.

        Returns:
            The sprite file's text, or None if conversion failed.

        """
        # A dropped file may be any PNG: a failed conversion is logged, never raised
        try:
            sprite_text = self._sprite_text_from_png(file_path)
        except OSError, ValueError, TypeError, AttributeError, pygame.error:
            self.log.exception('Error converting PNG to bitmappy format')
            return None

        self.log.info('Successfully converted PNG to bitmappy format: %s', file_path)
        return sprite_text

    def _sprite_text_from_png(self, file_path: str) -> str:
        """Convert a PNG file to the text of a bitmappy TOML sprite, checked.

        Every pixel keeps its color and alpha; only an alpha-0 pixel becomes the transparency
        key (sprite format version 2), so an opaque magenta pixel stays visible magenta.

        Args:
            file_path: Path to the PNG file to convert.

        Returns:
            The sprite file's text.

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
        self.log.info('Validating generated TOML text...')
        self._validate_toml_content(toml_content)
        return toml_content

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
    # TOML validation
    # ──────────────────────────────────────────────────────────────────────

    def _validate_toml_content(self, content: str) -> None:
        """Validate that generated TOML text has the required sections.

        Args:
            content: The TOML text to validate.

        Raises:
            ValueError: If the TOML text is missing required sections.

        """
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

    def _read_dropped_file(self, canvas: FileIOCanvas, file_path: str) -> AnimatedSprite | None:
        """Read and check a dropped file without touching the canvas.

        Args:
            canvas: The editor's canvas.
            file_path: The file the player dropped.

        Returns:
            AnimatedSprite | None: The sprite it holds; None when it was refused, and the player
            was shown why (the canvas shows its own load errors; any other is shown here).

        """
        try:
            return canvas.read_file_for_loading(file_path)
        except (
            OSError,
            ValueError,
            AttributeError,
            TypeError,
            KeyError,
            pygame.error,
        ) as error:
            self.log.exception('Error reading dropped file for the editor')
            self._report_load_failure(file_name=file_path, error=error)
            return None

    def _load_dropped_file(
        self, file_path: str, *, read_sprite: AnimatedSprite | None = None
    ) -> None:
        """Load a dropped sprite file or picture into the editor (the canvas converts a picture).

        Args:
            file_path: The file the player dropped: a sprite file, or a picture. It is named when
                the load fails.
            read_sprite: The file as the canvas read it before the editor asked about unsaved
                changes; None reads it now.

        """
        # A dropped file is a load boundary: a failed load is logged and shown, never raised
        try:
            self._load_into_canvas(file_path, read_sprite=read_sprite)
        except (
            OSError,
            ValueError,
            AttributeError,
            TypeError,
            KeyError,
            pygame.error,
        ) as error:
            self.log.exception('Error loading dropped file into editor')
            self._report_load_failure(file_name=file_path, error=error)

    def _report_load_failure(self, *, file_name: str, error: Exception) -> None:
        """Show the player a dropped file that could not be loaded (the caller has logged it).

        Through the canvas's ``report_load_failure``, the one reporter of a failed load
        (bugs/2026-12-13-browser-failed-file-open-is-silent.md); it used to be logged only.

        Args:
            file_name: The dropped file.
            error: Why it could not be loaded.

        """
        canvas = self._canvas()
        # The editor's canvas is made in its __init__, before any event can reach it, and is
        # never taken away: only the protocol (FileIOEditorContext) allows None
        if canvas is None:  # pragma: no cover - no drop reaches an editor without its canvas
            return
        canvas.report_load_failure(file_name=file_name, error=error)

    def _load_into_canvas(self, file_path: str, *, read_sprite: AnimatedSprite | None) -> None:
        """Load a sprite file or picture into the editor's canvas sprite, if there is one.

        Args:
            file_path: The sprite file or picture.
            read_sprite: The file already read by the canvas, or None.

        """
        self.log.info('=== STARTING _load_dropped_file ===')
        # The editor's canvas is the sprite that loads files (it was found by scanning the
        # scene's sprites for an on_load_file_event; the canvas is the only one that has it)
        canvas_sprite = self._canvas()

        if canvas_sprite is None:
            self.log.warning('Could not find canvas sprite to load the dropped file')
            return

        if not self._load_sprite_into_canvas(canvas_sprite, file_path, read_sprite=read_sprite):
            # The canvas has shown why, and a file it refused left it as it was: nothing more runs,
            # or the kept sprite's first frame would be copied into the canvas's pixel list,
            # whichever frame is shown, as
            # bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md records
            return
        self._transfer_loaded_sprite_pixels(canvas_sprite)
        self._finalize_sprite_load(canvas_sprite)

    def _load_sprite_into_canvas(
        self,
        canvas_sprite: LoadingCanvas,
        file_path: str,
        *,
        read_sprite: AnimatedSprite | None,
    ) -> bool:
        """Load a sprite file or picture into the canvas sprite (the canvas converts a picture).

        Args:
            canvas_sprite: The canvas sprite to load into.
            file_path: The sprite file or picture.
            read_sprite: The file already read by the canvas, or None.

        Returns:
            bool: True when the canvas loaded it; False when its load failed (shown by the canvas).

        """
        self.log.info('Loading dropped file: %s', file_path)
        self.log.info('Found canvas sprite: %s', type(canvas_sprite))

        # The canvas's load handler takes the file itself, as it takes an event naming it
        self.log.info('Calling on_load_file_event...')
        if not canvas_sprite.on_load_file_event(file_path, read_sprite=read_sprite):
            self.log.info('The canvas did not load %s', file_path)
            return False
        self.log.info('on_load_file_event completed')

        # Update border thickness after loading (in case canvas was resized)
        self.log.info('Updating border thickness after sprite load...')
        canvas_sprite._update_border_thickness()  # type: ignore[reportPrivateUsage]

        # Force a complete redraw to apply the new border settings
        self.log.info('Forcing canvas redraw with new border settings...')
        canvas_sprite.request_redraw()
        return True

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

        self.log.info('Dropped file loaded into editor')
