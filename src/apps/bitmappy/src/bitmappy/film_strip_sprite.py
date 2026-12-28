"""FilmStripSprite — sprite wrapper bridging the film strip widget and pygame sprite system."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

import pygame

from glitchygames.checks import required
from glitchygames.color import RGBA_COMPONENT_COUNT
from glitchygames.input.state import current_input
from glitchygames.sprites import BitmappySprite
from glitchygames.sprites.sprite_text import surface_rgba_pixels

from .constants import LOG
from .drop_answer import (
    PICTURE_EXTENSIONS,
    DropAnswer,
    not_mine,
    refusal_of_a_kind,
    refused,
    taken,
)
from .history.commands import FramePasteCommand

if TYPE_CHECKING:
    from bitmappy.protocols import EditorContext, FrameCanvas
    from glitchygames import events
    from glitchygames.sprites.animated import SpriteFrame

    from .film_strip import FilmStripWidget


class FilmStripSprite(BitmappySprite):
    """Sprite wrapper for the film strip widget.

    CRITICAL ARCHITECTURE NOTE:
    This sprite is the bridge between the film strip widget and the pygame sprite system.
    It MUST be updated continuously (every frame) to ensure preview animations run smoothly.

    KEY RESPONSIBILITIES:
    1. Continuous Animation Updates:
       - Updates film_strip_widget.update_animations() every frame
       - Passes delta time from the scene for smooth animation timing
       - Ensures preview animations run independently of user interaction

    2. Dirty Flag Management:
       - Marks itself as dirty when animations are running
       - This triggers redraws in the sprite group system
       - Ensures visual updates when animation frames advance

    3. Rendering Coordination:
       - Calls force_redraw() when needed (dirty or animations running)
       - Manages the relationship between animation state and visual updates

    DEBUGGING NOTES:
    - If animations stop: Check that this sprite's update() is called every frame
    - If animations are choppy: Verify _last_dt contains reasonable values
    - If no visual updates: Check that dirty flag is being set when animations run
    - If wrong timing: Verify delta time is being passed from scene update loop
    """

    def __init__(  # ruff: ignore[too-many-arguments]
        self,
        film_strip_widget: FilmStripWidget,
        *,
        x: int = 0,
        y: int = 0,
        width: int = 800,
        height: int = 100,
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> None:
        """Initialize the film strip sprite."""
        super().__init__(x=x, y=y, width=width, height=height, groups=groups)  # type: ignore[arg-type]
        self.film_strip_widget: FilmStripWidget | None = film_strip_widget
        # The editor, as every Bitmappy subsystem holds it, once the coordinator connects the strip
        self.parent_scene: EditorContext | None = None
        # The canvas a frame click shows its frame on, once the editor sets it
        self.parent_canvas: FrameCanvas | None = None
        self.name = 'Film Strip'

        # Create initial surface with alpha support
        self.image = pygame.Surface((width, height), pygame.SRCALPHA)
        self.rect = self.image.get_rect(x=x, y=y)

        # Force initial render
        self.dirty = 1

    @override
    def update(self) -> None:
        """Update the film strip sprite.

        Animation timing is handled by FilmStripCoordinator.update_film_strip_animation_timing(),
        which calls update_animations() on each widget and conditionally sets dirty=1
        only when a frame actually advances. This method only needs to re-render the
        sprite surface when the dirty flag has been set.
        """
        # Check if this sprite has been killed - if so, don't update
        if not self.groups():
            self.film_strip_widget = None
            return

        if self.dirty and self.film_strip_widget:
            self.force_redraw()

    def force_redraw(self) -> None:
        """Force a redraw of the film strip."""
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        # Clear the surface with copper brown to match film strip
        self.image.fill((100, 70, 55))  # Copper brown background

        # Render the film strip widget
        film_strip_widget.render(self.image)

    @override
    def kill(self) -> None:
        """Kill the sprite and clean up the widget reference."""
        # Clear the widget reference to prevent any lingering updates
        self.film_strip_widget = None
        # Call the parent kill method
        super().kill()

    def on_focus_lost(self) -> None:
        """Commit the name being typed: the scene took the keyboard focus (``is_active``) away."""
        required(self.film_strip_widget, what='the film strip widget').commit_rename()

    @override
    def on_mouse_button_down_event(self, event: events.MouseButtonEvent) -> None:
        """Take any button's press off the rename box, but on this strip, as a press elsewhere.

        The scene leaves the focus with a sprite under the press. The strip is the sprite, but
        only the name on it is a text box. The scene calls this before the button's own handler,
        which then finds the name committed and does the click's work.
        """
        if not self.is_active:
            return
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        strip_position = (int(event.pos[0] - self.rect.x), int(event.pos[1] - self.rect.y))
        if not (self.visible and film_strip_widget.is_on_rename_box(strip_position)):
            film_strip_widget.commit_rename()

    @override
    def on_left_mouse_button_down_event(self, event: events.MouseButtonEvent) -> None:
        """Handle mouse clicks on the film strip."""
        LOG.debug(f'FilmStripSprite: Mouse click at {event.pos}, rect: {self.rect}')
        if self.rect.collidepoint(event.pos) and self.film_strip_widget and self.visible:
            LOG.debug(
                'FilmStripSprite: Click is within bounds and sprite is visible, converting '
                'coordinates',
            )
            # Convert screen coordinates to film strip coordinates
            film_x = int(event.pos[0] - self.rect.x)
            film_y = int(event.pos[1] - self.rect.y)

            # Check for shift-click using the frame's polled input
            held_keys = current_input()
            is_shift_click = held_keys.key_pressed(pygame.K_LSHIFT) or held_keys.key_pressed(
                pygame.K_RSHIFT
            )

            # Handle click in the film strip widget
            LOG.debug(
                f'FilmStripSprite: Calling handle_click with coordinates ({film_x}, {film_y}),'
                f' shift={is_shift_click}',
            )
            clicked_frame = self.film_strip_widget.handle_click(
                (film_x, film_y),
                is_shift_click=is_shift_click,
            )
            LOG.debug(f'FilmStripSprite: Clicked frame: {clicked_frame}')

            if clicked_frame:
                animation, frame_idx = clicked_frame
                LOG.debug(f'FilmStripSprite: Loading frame {frame_idx} of animation {animation}')

                # Notify the canvas to change frame
                if self.parent_canvas is not None:
                    self.parent_canvas.show_frame(animation, frame_idx)

                # Notify the parent scene about the selection change
                if self.parent_scene is not None:
                    self.parent_scene.on_film_strip_frame_selected(
                        self.film_strip_widget,
                        animation,
                        frame_idx,
                    )
            else:
                LOG.debug('FilmStripSprite: No frame clicked, handle_click returned None')
        else:
            LOG.debug('FilmStripSprite: Click is outside bounds or no widget')

    @override
    def on_right_mouse_button_up_event(self, event: events.MouseButtonEvent) -> bool | None:  # type: ignore[override] # ty: ignore[incompatible-method-override]
        """Handle right mouse clicks on the film strip for onion skinning and color sampling.

        Returns:
            bool | None: True if the event was handled, False if not, None if not applicable.

        """
        LOG.info(f'FilmStripSprite: Right mouse UP at {event.pos}, rect: {self.rect}')
        if self.rect.collidepoint(event.pos) and self.film_strip_widget and self.visible:
            LOG.info(
                'FilmStripSprite: Right click UP is within '
                'bounds and sprite is visible, '
                'converting coordinates',
            )
            # Convert screen coordinates to film strip coordinates
            film_x = int(event.pos[0] - self.rect.x)
            film_y = int(event.pos[1] - self.rect.y)

            # Check for shift-right-click (screen sampling)
            held_keys = current_input()
            is_shift_click = held_keys.key_pressed(pygame.K_LSHIFT) or held_keys.key_pressed(
                pygame.K_RSHIFT
            )

            # First check if we clicked on a frame for color sampling
            clicked_frame = self.film_strip_widget.get_frame_at_position((film_x, film_y))
            if clicked_frame:
                animation, frame_idx = clicked_frame
                LOG.info(
                    f'FilmStripSprite: Right-clicked frame {animation}[{frame_idx}] for color'
                    f' sampling',
                )

                if is_shift_click:
                    # Shift-right-click: sample screen directly (RGB only)
                    LOG.info(
                        'FilmStripSprite: Shift-right-click detected - sampling screen directly',
                    )
                    if self.parent_scene is not None:
                        self.parent_scene.slider_manager.sample_color_from_screen(event.pos)
                else:
                    # Regular right-click: sample from sprite frame pixel data (RGBA)
                    self._sample_color_from_frame(animation, frame_idx, film_x, film_y)
                LOG.info('FilmStripSprite: Color sampling completed, returning early')
                return True  # Event was handled

            # Handle right-click in the film strip widget for onion skinning
            LOG.debug(
                f'FilmStripSprite: Calling handle_click with coordinates ({film_x}, {film_y}),'
                f' right_click=True',
            )
            clicked_frame = self.film_strip_widget.handle_click(
                (film_x, film_y),
                is_right_click=True,
            )
            LOG.debug(f'FilmStripSprite: Right-clicked frame: {clicked_frame}')
            return True  # Event was handled
        LOG.debug('FilmStripSprite: Right click UP is outside bounds or no widget')
        return False  # Event not handled

    def _get_frame_pixel_data(
        self,
        animation: str,
        frame_idx: int,
    ) -> tuple[Any, list[tuple[int, ...]]] | None:
        """Get pixel data and frame object for a specific animation frame.

        Args:
            animation: Animation name.
            frame_idx: Frame index.

        Returns:
            Tuple of (frame, pixel_data) or None if unavailable.

        """
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        if not film_strip_widget.animated_sprite:
            LOG.debug('FilmStripSprite: No animated sprite available for color sampling')
            return None

        frames = film_strip_widget.animated_sprite.animation_data.get(animation, [])
        if frame_idx >= len(frames):
            LOG.debug(f'FilmStripSprite: Frame index {frame_idx} out of range')
            return None

        frame = frames[frame_idx]

        pixel_data = frame.get_pixel_data()
        if not pixel_data:
            LOG.debug('FilmStripSprite: Frame pixel data is empty')
            return None

        return frame, pixel_data

    def _get_frame_dimensions(self, frame: SpriteFrame) -> tuple[int, int]:
        """Get the actual pixel dimensions of a frame.

        Args:
            frame: The sprite frame object.

        Returns:
            Tuple of (width, height).

        """
        return frame.image.get_size()

    def _find_frame_layout(self, animation: str, frame_idx: int) -> pygame.Rect | None:
        """Find the screen layout rectangle for a specific animation frame.

        Args:
            animation: Animation name.
            frame_idx: Frame index.

        Returns:
            The frame layout Rect, or None if not found.

        """
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        for (
            anim_name,
            frame_idx_check,
        ), frame_rect in film_strip_widget.frame_layouts.items():
            if anim_name == animation and frame_idx_check == frame_idx:
                return frame_rect

        LOG.debug(f'FilmStripSprite: Could not find frame layout for {animation}[{frame_idx}]')
        return None

    def _screen_to_pixel_coords(
        self,
        film_x: int,
        film_y: int,
        frame_layout: pygame.Rect,
        actual_width: int,
        actual_height: int,
    ) -> tuple[int, int] | None:
        """Convert film strip screen coordinates to pixel coordinates within a frame.

        Args:
            film_x: X coordinate within the film strip.
            film_y: Y coordinate within the film strip.
            frame_layout: The frame's screen layout Rect.
            actual_width: Actual pixel width of the frame.
            actual_height: Actual pixel height of the frame.

        Returns:
            Tuple of (pixel_x, pixel_y) or None if outside bounds.

        """
        relative_x = film_x - frame_layout.x
        relative_y = film_y - frame_layout.y

        if not (0 <= relative_x < frame_layout.width and 0 <= relative_y < frame_layout.height):
            LOG.debug('FilmStripSprite: Click outside frame bounds')
            return None

        # Account for frame border (4px on each side)
        frame_content_width = frame_layout.width - 8
        frame_content_height = frame_layout.height - 8

        pixel_x = int((relative_x - 4) * actual_width / frame_content_width)
        pixel_y = int((relative_y - 4) * actual_height / frame_content_height)

        pixel_x = max(0, min(pixel_x, actual_width - 1))
        pixel_y = max(0, min(pixel_y, actual_height - 1))
        return pixel_x, pixel_y

    def _update_color_sliders(self, red: int, green: int, blue: int, alpha: int) -> None:
        """Update parent scene color sliders with sampled RGBA values.

        Args:
            red: Red channel value.
            green: Green channel value.
            blue: Blue channel value.
            alpha: Alpha channel value.

        """
        if self.parent_scene is None:
            return

        self.parent_scene.apply_color(red=red, green=green, blue=blue, alpha=alpha)

        LOG.info(
            f'FilmStripSprite: Updated sliders with sampled color R:{red}, G:{green},'
            f' B:{blue}, A:{alpha}',
        )

    def _sample_color_from_frame(
        self,
        animation: str,
        frame_idx: int,
        film_x: int,
        film_y: int,
    ) -> None:
        """Sample color from a sprite frame pixel data.

        Args:
            animation: Animation name
            frame_idx: Frame index
            film_x: X coordinate within the film strip
            film_y: Y coordinate within the film strip

        """
        try:
            sampled_color = self._sample_frame_pixel_color(animation, frame_idx, film_x, film_y)
        except IndexError, ValueError, TypeError:
            LOG.exception('FilmStripSprite: Error sampling color from frame')
            return

        if sampled_color is None:
            return

        red, green, blue, alpha = sampled_color
        self._update_color_sliders(red, green, blue, alpha)

    def _sample_frame_pixel_color(
        self,
        animation: str,
        frame_idx: int,
        film_x: int,
        film_y: int,
    ) -> tuple[int, int, int, int] | None:
        """Read the color of the frame pixel under a film strip position.

        Args:
            animation: Animation name
            frame_idx: Frame index
            film_x: X coordinate within the film strip
            film_y: Y coordinate within the film strip

        Returns:
            The pixel's (red, green, blue, alpha) color (alpha 255 for an RGB pixel), or None
            when the position is not over a pixel of the frame.

        """
        result = self._get_frame_pixel_data(animation, frame_idx)
        if result is None:
            return None

        frame, pixel_data = result
        actual_width, actual_height = self._get_frame_dimensions(frame)

        frame_layout = self._find_frame_layout(animation, frame_idx)
        if not frame_layout:
            return None

        pixel_coords = self._screen_to_pixel_coords(
            film_x,
            film_y,
            frame_layout,
            actual_width,
            actual_height,
        )
        if pixel_coords is None:
            return None

        pixel_x, pixel_y = pixel_coords
        pixel_num = pixel_y * actual_width + pixel_x

        if pixel_num >= len(pixel_data):
            LOG.debug(
                f'FilmStripSprite: Pixel index {pixel_num} out of range for pixel data length'
                f' {len(pixel_data)}',
            )
            return None

        color = pixel_data[pixel_num]
        if len(color) == RGBA_COMPONENT_COUNT:
            red, green, blue, alpha = color
        else:
            red, green, blue = color
            alpha = 255

        LOG.debug(
            f'FilmStripSprite: Sampled color from frame {animation}[{frame_idx}] pixel'
            f' ({pixel_x}, {pixel_y}) - R:{red}, G:{green}, B:{blue}, A:{alpha}',
        )

        return red, green, blue, alpha

    def set_parent_canvas(self, canvas: FrameCanvas) -> None:
        """Set the parent canvas for frame changes."""
        self.parent_canvas = canvas

    def on_drop_file_event(self, event: events.DropFileEvent) -> DropAnswer:
        """Handle drop file event on film strip.

        Args:
            event: The pygame event containing the dropped file information.

        Returns:
            DropAnswer: Not mine when the drop is not on this strip; refused (with its reason)
            when it is on the strip but the file is not a picture, cannot be read, or has no
            frame to go to; taken when the picture was used (``drop_answer.py``).

        """
        # Get current mouse position since drop events don't include position
        mouse_position = current_input().mouse_position

        # Check if the drop is within the film strip bounds. A hidden strip (scrolled out of
        # view) keeps its last rect, the one the strip shown there now has: it takes no drop
        if not self.visible or not self.rect.collidepoint(mouse_position):
            return not_mine()

        # Get the file path from the event
        file_path = event.file
        LOG.debug(f'FilmStripSprite: File dropped on film strip: {file_path}')

        # Check if it's an image file we can handle
        if not file_path.lower().endswith(PICTURE_EXTENSIONS):
            LOG.debug(f'FilmStripSprite: Unsupported file type: {file_path}')
            return refusal_of_a_kind(
                target='a film strip',
                takes='pictures',
                extensions=PICTURE_EXTENSIONS,
                file=file_path,
            )

        # Convert screen coordinates to film strip coordinates
        film_x = mouse_position[0] - self.rect.x
        film_y = mouse_position[1] - self.rect.y

        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        # Check if drop is on a specific frame
        clicked_frame = film_strip_widget.get_frame_at_position((int(film_x), int(film_y)))

        if clicked_frame:
            # Drop on existing frame - replace its contents
            animation, frame_idx = clicked_frame
            LOG.debug(f'FilmStripSprite: Dropping on frame {animation}[{frame_idx}]')
            return self._replace_frame_with_image(file_path, animation, frame_idx)
        # Drop on film strip but not on a frame - insert new frame
        LOG.debug('FilmStripSprite: Dropping on film strip area, inserting new frame')
        return self._insert_image_as_new_frame(file_path, int(film_x), int(film_y))

    @override
    def on_mouse_motion_event(self, event: events.MouseMotionEvent) -> None:
        """Handle mouse motion events for drag hover effects.

        Args:
            event: The pygame mouse motion event.

        """
        if not self.film_strip_widget or not self.visible:
            return

        if self.rect.collidepoint(event.pos):
            # Convert screen coordinates to film strip coordinates
            film_x = int(event.pos[0] - self.rect.x)
            film_y = int(event.pos[1] - self.rect.y)

            # Snapshot previous hover state to detect changes
            previous_hovered_frame = self.film_strip_widget.hovered_frame
            previous_hovered_preview = self.film_strip_widget.hovered_preview

            # Handle all hover effects (frames, previews, removal buttons)
            self.film_strip_widget.handle_hover((film_x, film_y))

            # Check if hovering over a specific frame
            hovered_frame = self.film_strip_widget.get_frame_at_position((film_x, film_y))

            if hovered_frame:
                self.film_strip_widget.hovered_frame = hovered_frame
            else:
                self.film_strip_widget.hovered_frame = None
                # Check if hovering over preview area
                hovered_preview = self.film_strip_widget.get_preview_at_position((film_x, film_y))
                if hovered_preview:
                    self.film_strip_widget.hovered_preview = hovered_preview
                else:
                    self.film_strip_widget.hovered_preview = None
                    self.film_strip_widget.is_hovering_strip = True

            # Only mark dirty if hover state actually changed
            hover_changed = (
                self.film_strip_widget.hovered_frame != previous_hovered_frame
                or self.film_strip_widget.hovered_preview != previous_hovered_preview
            )
            if hover_changed:
                self.film_strip_widget.mark_dirty()
        elif (
            self.film_strip_widget.hovered_frame is not None
            or self.film_strip_widget.hovered_preview is not None
            or self.film_strip_widget.is_hovering_strip
        ):
            # Only clear and redirty if we were previously hovering
            self._clear_hover_effects()

    def _show_frame_hover_effect(self, frame_info: tuple[str, int]) -> None:
        """Show visual feedback for hovering over a frame.

        Args:
            frame_info: Tuple of (animation, frame_idx) for the hovered frame.

        """
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        animation, frame_idx = frame_info
        LOG.debug(f'FilmStripSprite: Hovering over frame {animation}[{frame_idx}]')

        # Set hover state in the film strip widget
        film_strip_widget.hovered_frame = frame_info
        # Keep strip hover active even when hovering over frame
        film_strip_widget.mark_dirty()

        # Mark this sprite as dirty to trigger redraw
        self.dirty = 1

    def _show_preview_hover_effect(self, animation_name: str) -> None:
        """Show visual feedback for hovering over a preview area.

        Args:
            animation_name: Name of the animation being previewed.

        """
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        LOG.debug(f'FilmStripSprite: Hovering over preview {animation_name}')

        # Set hover state in the film strip widget
        film_strip_widget.hovered_preview = animation_name
        # Keep strip hover active even when hovering over preview
        film_strip_widget.mark_dirty()

        # Mark this sprite as dirty to trigger redraw
        self.dirty = 1

    def _show_strip_hover_effect(self) -> None:
        """Show visual feedback for hovering over the film strip area."""
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        LOG.debug('FilmStripSprite: Hovering over film strip area')

        # Set hover state in the film strip widget
        film_strip_widget.hovered_frame = None
        film_strip_widget.is_hovering_strip = True
        film_strip_widget.mark_dirty()

        # Mark this sprite as dirty to trigger redraw
        self.dirty = 1

    def _clear_hover_effects(self) -> None:
        """Clear all hover effects, only marking dirty if state changed."""
        if not self.film_strip_widget:
            return

        self.film_strip_widget.hovered_frame = None
        self.film_strip_widget.hovered_preview = None
        self.film_strip_widget.is_hovering_strip = False
        self.film_strip_widget.hovered_removal_button = None
        self.film_strip_widget.mark_dirty()

    def _get_canvas_dimensions(self) -> tuple[int, int]:
        """Get the current canvas dimensions for image resizing.

        Returns:
            Tuple of (width, height) for the canvas.

        """
        if self.parent_canvas is not None:
            return self.parent_canvas.pixels_across, self.parent_canvas.pixels_tall
        if self.parent_scene is not None:
            return self.parent_scene.canvas.pixels_across, self.parent_scene.canvas.pixels_tall
        return 32, 32  # Default fallback

    def _convert_image_to_sprite_frame(self, file_path: str) -> SpriteFrame | DropAnswer:
        """Convert an image file to a SpriteFrame.

        Args:
            file_path: Path to the image file to convert.

        Returns:
            SpriteFrame | DropAnswer: The frame, or the refusal (carrying the error) when the
            image could not be read.

        """
        # A dropped file may be any image: a failed conversion is logged and refused, never
        # raised. The refusal carries the error, and the editor's drop shows it through the
        # canvas's one reporter of a failed load, so the message reads as a canvas's. The strip
        # used to answer "not taken", so the drop went on to the canvas, as
        # bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md records
        try:
            frame = self._load_image_as_sprite_frame(file_path)
        except (pygame.error, OSError, ValueError, AttributeError) as error:
            LOG.exception(f'FilmStripSprite: Failed to convert image {file_path}')
            return refused(error=error)

        LOG.debug('FilmStripSprite: Successfully converted image to sprite frame')
        return frame

    def _load_image_as_sprite_frame(self, file_path: str) -> SpriteFrame:
        """Load an image file as an RGBA SpriteFrame of the canvas size.

        Args:
            file_path: Path to the image file to convert.

        Returns:
            The new SpriteFrame.

        """
        # Load the image
        image = pygame.image.load(file_path)

        # Get current canvas size for resizing
        canvas_width, canvas_height = self._get_canvas_dimensions()

        # Resize image to match canvas size
        if image.get_size() != (canvas_width, canvas_height):
            image = pygame.transform.scale(image, (canvas_width, canvas_height))

        # Convert to RGBA if needed, preserving transparency
        if image.get_flags() & pygame.SRCALPHA:
            # Image already has alpha - keep it
            pass
        else:
            # Convert RGB to RGBA by adding alpha channel
            rgba_image = pygame.Surface((canvas_width, canvas_height), pygame.SRCALPHA)
            rgba_image.blit(image, (0, 0))
            image = rgba_image

        # The image has an alpha channel by now; read it through the shared row-major reader
        pixels = surface_rgba_pixels(surface=image)

        # Create a new SpriteFrame with the surface
        from glitchygames.sprites import SpriteFrame

        frame = SpriteFrame(image, duration=0.1)  # 0.1 second duration
        frame.set_pixel_data(pixels)
        return frame

    def _replace_frame_with_image(
        self, file_path: str, animation: str, frame_idx: int
    ) -> DropAnswer:
        """Replace an existing frame with image content.

        Args:
            file_path: Path to the image file.
            animation: Animation name.
            frame_idx: Frame index to replace.

        Returns:
            DropAnswer: Taken, or refused with why the frame was not replaced.

        """
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        LOG.debug(f'FilmStripSprite: Replacing frame {animation}[{frame_idx}] with image')

        # Convert image to sprite frame
        new_frame = self._convert_image_to_sprite_frame(file_path)
        if isinstance(new_frame, DropAnswer):
            return new_frame

        # Get the current frame and replace it
        if not film_strip_widget.animated_sprite:
            LOG.error('FilmStripSprite: No animated sprite available')
            return refused(reason='the strip has no sprite to put a frame in')

        frames = film_strip_widget.animated_sprite.animation_data.get(animation, [])
        if frame_idx >= len(frames):
            LOG.error(f'FilmStripSprite: Frame index {frame_idx} out of range')
            return refused(reason=f'{animation} has no frame {frame_idx} to replace')

        # The picture replaces the frame's pixels and duration, as a paste does, so it is one
        # undo step on that frame's own stack, as paste and paint are (BUGS.md #151): the command
        # also shows the new pixels on the canvas when the canvas shows that frame
        parent_scene = required(self.parent_scene, what='the parent scene')
        target_frame = frames[frame_idx]
        replace_command = FramePasteCommand(
            editor=parent_scene,
            animation=animation,
            frame=frame_idx,
            old_pixels=target_frame.get_pixel_data(),
            old_duration=target_frame.duration,
            new_pixels=new_frame.get_pixel_data(),
            new_duration=new_frame.duration,
        )
        replace_command.execute()
        parent_scene.undo_redo_manager.push_frame_command(animation, frame_idx, replace_command)

        # Mark as dirty for redraw
        film_strip_widget.mark_dirty()
        parent_scene.canvas.request_redraw()

        LOG.debug(f'FilmStripSprite: Successfully replaced frame {animation}[{frame_idx}]')
        return taken()

    def _insert_image_as_new_frame(self, file_path: str, _film_x: int, _film_y: int) -> DropAnswer:
        """Insert image as a new frame in the film strip.

        Args:
            file_path: Path to the image file.
            _film_x: X coordinate of drop position (unused, kept for API compatibility).
            _film_y: Y coordinate of drop position (unused, kept for API compatibility).

        Returns:
            DropAnswer: Taken, or refused with why no frame was added.

        """
        film_strip_widget = required(self.film_strip_widget, what='the film strip widget')
        LOG.debug('FilmStripSprite: Inserting new frame from image')

        # Convert image to sprite frame
        new_frame = self._convert_image_to_sprite_frame(file_path)
        if isinstance(new_frame, DropAnswer):
            return new_frame

        # Determine which animation to add to
        current_animation = film_strip_widget.current_animation
        if not current_animation:
            LOG.error('FilmStripSprite: No current animation selected')
            return refused(reason='no animation is selected to add the frame to')

        # Determine insertion position based on drop location.
        # Currently inserts at the end; position-based insertion could be added later.
        animated_sprite = required(
            film_strip_widget.animated_sprite, what="the film strip's animated sprite"
        )
        insert_index = len(animated_sprite.animation_data[current_animation])

        # Insert, record and select the frame as one undo step, as a frame tab's insert does
        film_strip_widget.event_handler.insert_frame_as_one_undo_step(new_frame, insert_index)

        LOG.debug(
            'FilmStripSprite: Successfully inserted new frame at'
            f' {current_animation}[{insert_index}]',
        )
        return taken()
