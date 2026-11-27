"""AnimatedCanvasSprite — main pixel-editing canvas for animated sprites."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self, cast, override

import pygame

from glitchygames.checks import required
from glitchygames.color import (
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)
from glitchygames.dirty_marks import mark_dirty_for_redraw
from glitchygames.input.state import current_input
from glitchygames.render_target import display_surface
from glitchygames.sprites import BitmappySprite, SpriteFactory
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.sprites.file_format import detect_file_format

from .canvas_interfaces import (
    AnimatedCanvasInterface,
    AnimatedCanvasRenderer,
    AnimatedSpriteSerializer,
)
from .constants import (
    LARGE_SPRITE_DIMENSION,
    LOG,
    MIN_PIXEL_DISPLAY_SIZE,
)
from .panning import PanSession, can_pan_to, shift_pixels
from .pixel_ops import brush_color_for
from .pixel_sprite import BitmapPixelSprite

if TYPE_CHECKING:
    from collections.abc import Sequence

    from bitmappy.editor import BitmapEditorScene
    from glitchygames import events


def pixel_row_repair_notice(sprite: object) -> str:
    """Say that loading repaired a sprite's pixel rows, for the AI text box.

    The loader pads ragged rows and keeps blank lines as transparent rows (normalize_pixel_rows)
    and records what it did in ``pixel_row_repairs``. Saving writes the repaired grid, so the
    person editing is told rather than finding out from the file.

    Args:
        sprite: The loaded sprite; only an AnimatedSprite records repairs.

    Returns:
        str: A line to append to the text box ('' when nothing was repaired), starting with a
            line break.

    """
    if not isinstance(sprite, AnimatedSprite) or not sprite.pixel_row_repairs:
        return ''
    repairs = sprite.pixel_row_repairs
    # Each repair is '<label>: <repair>'; a block (or the palette) can have several
    repaired_blocks = {repair.split(': ', 1)[0] for repair in repairs}
    return (
        f'\nRepaired the pixel rows of {len(repaired_blocks)} block(s) while loading (details '
        'in the log). Saving writes the repaired rows.'
    )


class AnimatedCanvasSprite(BitmappySprite):  # ruff: ignore[too-many-public-methods]
    """Animated Canvas Sprite for editing animated sprites."""

    log = LOG

    # True while a file loads: its frame selections are not undo steps (BUGS.md #211 item 5).
    # A class default, since __init__ shows the first frame before it could set it
    _loading_sprite: bool = False

    def __init__(  # ruff: ignore[too-many-arguments]
        self,
        animated_sprite: AnimatedSprite,
        *,
        name: str = 'Animated Canvas',
        x: int = 0,
        y: int = 0,
        pixels_across: int = 32,
        pixels_tall: int = 32,
        pixel_width: int = 16,
        pixel_height: int = 16,
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> None:
        """Initialize the Animated Canvas Sprite."""
        # Initialize dimensions and get canvas size
        width, height = self._initialize_dimensions(
            pixels_across,
            pixels_tall,
            pixel_width,
            pixel_height,
        )

        # Initialize parent class first to create rect
        super().__init__(
            x=x,
            y=y,
            width=width,
            height=height,
            name=name,
            groups=groups,  # type: ignore[arg-type]
        )

        # Override pixels_across and pixels_tall with correct pixel dimensions
        # (BitmappySprite.__init__ sets them to screen dimensions)
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall

        # Parent scene reference, set externally after construction
        self.parent_scene: BitmapEditorScene | None = None

        # Initialize sprite data and frame management
        self._initialize_sprite_data(animated_sprite)

        # Initialize pixel arrays and color settings
        self._initialize_pixel_arrays()

        # No pan gesture in progress yet
        self._initialize_panning()

        # Initialize canvas surface and UI components
        self._initialize_canvas_surface(x, y, width, height, groups)  # type: ignore[arg-type]

        # Initialize hover tracking for pixel hover effects
        self.hovered_pixel: tuple[int, int] | None = None

        # Initialize hover tracking for canvas border effect
        self.is_hovered: bool = False

        # True when a drag has painted the frame's pixels this frame: its picture (and so its
        # film strip thumbnail and visible bounds) is rebuilt once, before the frame is drawn
        # (rebuild_frame_painted_by_drag, from the editor's update)
        self._drag_frame_painted: bool = False

        # True while a repaint is asked for and not yet done (request_redraw): the canvas's
        # update() does it, or the editor's last step of the frame (repaint_if_requested) for a
        # request made after the canvas updated
        self._repaint_requested: bool = False

        # Mini view reference for synchronized pixel updates (set externally)
        self.mini_view: AnimatedCanvasSprite | None = None

    def _initialize_dimensions(
        self,
        pixels_across: int,
        pixels_tall: int,
        pixel_width: int,
        pixel_height: int,
    ) -> tuple[int, int]:
        """Initialize canvas dimensions and pixel sizing.

        Args:
            pixels_across: Number of pixels across the canvas
            pixels_tall: Number of pixels tall the canvas
            pixel_width: Width of each pixel in screen coordinates
            pixel_height: Height of each pixel in screen coordinates

        Returns:
            Tuple of (width, height) for the canvas surface

        """
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self.pixel_width = pixel_width
        self.pixel_height = pixel_height
        width = self.pixels_across * self.pixel_width
        height = self.pixels_tall * self.pixel_height
        return width, height

    def _initialize_sprite_data(self, animated_sprite: AnimatedSprite) -> None:
        """Initialize animated sprite and frame data.

        Args:
            animated_sprite: The animated sprite to associate with this canvas

        """
        self.animated_sprite: AnimatedSprite = animated_sprite
        # Use the sprite's current animation if set and not empty, otherwise start empty
        if hasattr(animated_sprite, 'current_animation') and animated_sprite.current_animation:
            self.current_animation = animated_sprite.current_animation
        else:
            self.current_animation = ''  # Start with empty animation
        # Sync the canvas frame with the animated sprite's current frame
        self.current_frame = animated_sprite.current_frame
        self.log.debug(
            'Canvas initialized - animated_sprite.current_frame=%s, canvas.current_frame=%s',
            animated_sprite.current_frame,
            self.current_frame,
        )

        # Initialize manual frame selection flag to allow automatic animation updates
        self._manual_frame_selected = False

        # Sync canvas pixels with the current frame
        self._update_canvas_from_current_frame()

    def _initialize_pixel_arrays(self) -> None:
        """Initialize pixel arrays and color settings."""
        # Initialize pixels with magenta as the transparent/background color (RGBA)
        self.pixels = [TRANSPARENCY_KEY_COLOR] * (self.pixels_across * self.pixels_tall)
        self.background_color = (128, 128, 128)
        # Declared RGBA so apply_color can assign any color (BUGS.md #155 item 6)
        self.active_color: tuple[int, int, int, int] = (0, 0, 0, 255)
        # The eraser: painting leaves the transparency key, whatever the active color
        self.erasing = False
        # Set border thickness using the internal method
        self._update_border_thickness()

    @property
    def brush_color(self) -> tuple[int, int, int, int]:
        """The color a click, a drag or a fill paints: the key while erasing, else the active color.

        Returns:
            tuple[int, int, int, int]: The RGBA color.

        """
        return brush_color_for(color=self.active_color, erasing=self.erasing)

    def _update_border_thickness(self) -> None:
        """Update border thickness based on pixel size.

        For large sprites where pixel size becomes very small, use no border
        to prevent grid from consuming all space. This happens when the 320x320
        constraint kicks in, making pixel size 2x2 or smaller.

        For very large sprites (128x128), also disable borders to prevent visual clutter.
        """
        # Disable borders for very small pixels (2x2 or smaller) or very large sprites (128x128)
        should_disable_borders = (
            (
                self.pixel_width <= MIN_PIXEL_DISPLAY_SIZE
                and self.pixel_height <= MIN_PIXEL_DISPLAY_SIZE
            )  # Very small pixels
            or (
                self.pixels_across >= LARGE_SPRITE_DIMENSION
                or self.pixels_tall >= LARGE_SPRITE_DIMENSION
            )  # Very large sprites
        )

        old_border_thickness = getattr(self, 'border_thickness', 1)
        self.border_thickness = 0 if should_disable_borders else 1

        # Clear pixel cache if border thickness changed
        if old_border_thickness != self.border_thickness:
            BitmapPixelSprite.PIXEL_CACHE.clear()
            self.log.info(
                'Cleared pixel cache due to border thickness change (%s -> %s)',
                old_border_thickness,
                self.border_thickness,
            )

        self.log.info(
            'Border thickness set to %s (pixel size: %sx%s, sprite size: %sx%s)',
            self.border_thickness,
            self.pixel_width,
            self.pixel_height,
            self.pixels_across,
            self.pixels_tall,
        )

    def _initialize_panning(self) -> None:
        """Start with no pan in progress (see src/apps/bitmappy/src/bitmappy/panning.py)."""
        self.pan_session: PanSession | None = None

    def _current_sprite_frame(self) -> SpriteFrame | None:
        """Return the frame the canvas shows, or None when it shows no frame.

        Returns:
            The frame, or None.

        """
        frames = self.animated_sprite.animations
        if self.current_animation in frames and 0 <= self.current_frame < len(
            frames[self.current_animation],
        ):
            return frames[self.current_animation][self.current_frame]
        return None

    def pan_canvas(self, delta_x: int, delta_y: int) -> None:
        """Move the shown frame's pixels one step, as part of the pan gesture in progress.

        The first step of a gesture (or the first on another frame) starts a new
        PanSession from the frame's pixels. If the frame changed since the last step (an
        edit made during the gesture), the gesture continues from the edited pixels, so
        the edit is kept. A step that would move the gesture's source pixels more than
        MAX_PAN_DISTANCE is ignored. The moved pixels are written into the frame.

        Args:
            delta_x: Horizontal step (-1 left, 0, or 1 right).
            delta_y: Vertical step (-1 up, 0, or 1 down).

        """
        frame = self._current_sprite_frame()
        if frame is None:
            self.log.debug('No frame shown - nothing to pan')
            return

        frame_pixels = frame.get_pixel_data()
        session = self.pan_session
        if session is None or not session.is_for(
            animation=self.current_animation,
            frame_index=self.current_frame,
        ):
            session = PanSession.starting_from(
                animation=self.current_animation,
                frame_index=self.current_frame,
                pixels=frame_pixels,
            )
        elif tuple(frame_pixels) != session.panned_pixels:
            session = session.rebased_on(pixels=frame_pixels)

        new_offset_x = session.offset_x + delta_x
        new_offset_y = session.offset_y + delta_y
        if not can_pan_to(offset_x=new_offset_x, offset_y=new_offset_y):
            self.log.debug('Cannot pan to (%s, %s) - out of bounds.', new_offset_x, new_offset_y)
            self.pan_session = session
            return

        frame_width, frame_height = frame.get_size()
        panned_pixels = shift_pixels(
            pixels=session.source_pixels,
            width=frame_width,
            height=frame_height,
            offset_x=new_offset_x,
            offset_y=new_offset_y,
        )
        self.pan_session = session.moved_to(
            offset_x=new_offset_x,
            offset_y=new_offset_y,
            panned_pixels=panned_pixels,
        )
        self.replace_frame_pixels(
            animation=self.current_animation,
            frame_index=self.current_frame,
            pixels=panned_pixels,
        )

    def end_panning(self) -> PanSession | None:
        """End the pan gesture in progress, leaving the frame as the gesture left it.

        Returns:
            The finished gesture (for undo), or None if none was in progress.

        """
        finished_session = self.pan_session
        self.pan_session = None
        return finished_session

    def replace_frame_pixels(
        self,
        *,
        animation: str,
        frame_index: int,
        pixels: Sequence[tuple[int, ...]],
    ) -> bool:
        """Replace all of a frame's pixels, keeping the canvas and film strips in step.

        Args:
            animation: The frame's animation.
            frame_index: The frame's index.
            pixels: The new pixels, row by row.

        Returns:
            True if the frame exists and was changed, False otherwise.

        """
        frames = self.animated_sprite.animations
        if animation not in frames or not 0 <= frame_index < len(frames[animation]):
            self.log.warning('Frame %s[%s] not found - pixels not replaced', animation, frame_index)
            return False

        frames[animation][frame_index].set_pixel_data(pixels)
        self.animated_sprite.clear_surface_cache()

        if animation == self.current_animation and frame_index == self.current_frame:
            self.pixels = list(pixels)
            self.dirty = 1

        if self.parent_scene:
            self.parent_scene.film_strip_coordinator.update_film_strips_for_animated_sprite_update()
        return True

    def _initialize_canvas_surface(
        self,
        x: int,
        y: int,
        _width: int,
        _height: int,
        _groups: pygame.sprite.LayeredDirty | None,  # type: ignore[type-arg]
    ) -> None:
        """Initialize canvas surface and interface components.

        Args:
            x: X position of the canvas
            y: Y position of the canvas
            _width: Width of the canvas surface (unused, uses self.width)
            _height: Height of the canvas surface (unused, uses self.height)
            _groups: Sprite groups to add components to (unused, already added in super().__init__)

        """
        # Create initial surface
        self.image = pygame.Surface((self.width, self.height))
        self.rect = self.image.get_rect(x=x, y=y)

        # Initialize interface components for animated sprites
        self.canvas_interface = AnimatedCanvasInterface(self)
        # Sync the canvas interface with the canvas's current frame
        self.canvas_interface.set_current_frame(self.current_animation, self.current_frame)
        self.sprite_serializer = AnimatedSpriteSerializer()
        self.canvas_renderer = AnimatedCanvasRenderer(self)

        # Multiple film strips disabled - only showing first animation

        # Film strips will be created in the main scene after canvas setup

        # Film strip sprites are added to groups in _create_multiple_film_strips

        # Show the first frame
        self.show_frame(self.current_animation, self.current_frame)

        # The first picture, painted now: the canvas has no image until it is
        self.dirty = 1
        self.force_redraw()

    def _get_current_frame_pixels(self) -> list[tuple[int, int, int, int]]:
        """Get pixel data from the current frame of the animated sprite as RGBA.

        Returns:
            list[tuple[int, int, int, int]]: The current frame pixels.

        """
        pixels = []

        # Check if this is a static sprite (no frames)
        if (
            not hasattr(self.animated_sprite, '_animations') or not self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
        ):
            # Static sprite - get pixels directly
            if hasattr(self.animated_sprite, 'get_pixel_data'):
                pixels = cast(
                    'list[tuple[int, ...]]',
                    self.animated_sprite.get_pixel_data(),  # type: ignore[union-attr] # ty: ignore[not-callable]
                )
                self.log.debug(
                    'Got pixels from animated_sprite.get_pixel_data(): %s pixels, first few: %s',
                    len(pixels),
                    pixels[:5],
                )
            elif hasattr(self.animated_sprite, 'pixels'):
                pixels = cast(
                    'list[tuple[int, ...]]',
                    self.animated_sprite.pixels.copy(),  # type: ignore[union-attr] # ty: ignore[missing-attribute]
                )
                self.log.debug(
                    'Got pixels from animated_sprite.pixels: %s pixels, first few: %s',
                    len(pixels),
                    pixels[:5],
                )

        # Animated sprite with frames
        current_animation = self.current_animation
        current_frame = self.current_frame
        self.log.debug(
            "Getting frame pixels for animation '%s', frame %s",
            current_animation,
            current_frame,
        )

        if current_animation in self.animated_sprite._animations and current_frame < len(  # type: ignore[reportPrivateUsage]
            self.animated_sprite._animations[current_animation],  # type: ignore[reportPrivateUsage]
        ):
            frame = self.animated_sprite._animations[current_animation][current_frame]  # type: ignore[reportPrivateUsage]
            if hasattr(frame, 'get_pixel_data'):
                pixels = frame.get_pixel_data()
                self.log.debug(
                    'Got pixels from frame.get_pixel_data(): %s pixels, first few: %s',
                    len(pixels),
                    pixels[:5],
                )
            else:
                self.log.warning('Frame has no get_pixel_data method')
        else:
            self.log.warning(
                "Animation '%s' or frame %s not found",
                current_animation,
                current_frame,
            )

        # Fallback to static pixels
        if not pixels:
            pixels = self.pixels.copy()
            self.log.debug(
                'Using fallback canvas pixels: %s pixels, first few: %s',
                len(pixels),
                pixels[:5],
            )

        # Ensure all pixels are RGBA format
        rgba_pixels: list[tuple[int, int, int, int]] = []
        for pixel in pixels:
            if len(pixel) == RGBA_COMPONENT_COUNT:
                rgba_pixels.append((pixel[0], pixel[1], pixel[2], pixel[3]))
            else:
                # Convert RGB to RGBA with full opacity
                rgba_pixels.append((pixel[0], pixel[1], pixel[2], 255))

        return rgba_pixels

    def _update_canvas_from_current_frame(self) -> None:
        """Update the canvas pixels with the current frame data."""
        # Use the canvas's current animation and frame (not the animated sprite's)
        current_animation = self.current_animation
        current_frame = self.current_frame
        self.log.info(
            'DEBUG: Syncing canvas with frame %s[%s]',
            current_animation,
            current_frame,
        )
        if current_animation in self.animated_sprite._animations and current_frame < len(  # type: ignore[reportPrivateUsage]
            self.animated_sprite._animations[current_animation],  # type: ignore[reportPrivateUsage]
        ):
            frame = self.animated_sprite._animations[current_animation][current_frame]  # type: ignore[reportPrivateUsage]
            frame_pixels = frame.get_pixel_data()
            self.log.info(
                'DEBUG: Frame pixels: %s pixels, first few: %s',
                len(frame_pixels),
                frame_pixels[:5],
            )
            self.log.info(
                'DEBUG: Frame pixel types: %s',
                [type(p) for p in frame_pixels[:3]],
            )
            self.log.info(
                'DEBUG: All frame pixels same color: %s',
                len(set(frame_pixels)) == 1,
            )
            self.pixels = frame_pixels
            self.log.info('Updated canvas pixels from frame %s', current_frame)
            # Mark canvas dirty to ensure redraw applies per-pixel alpha on load
            self.dirty = 1
        else:
            self.log.info(
                "DEBUG: Animation '%s' or frame %s not found",
                current_animation,
                current_frame,
            )

    def set_frame(self, frame_index: int) -> None:
        """Set the current frame index for the current animation."""
        frames = self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
        if self.current_animation in frames and 0 <= frame_index < len(
            frames[self.current_animation],
        ):
            # Store the current playing state
            was_playing = self.animated_sprite.is_playing

            # Pause the animation when manually selecting frames
            self.animated_sprite.pause()

            self.current_frame = frame_index
            self.animated_sprite.set_frame(frame_index)

            # Mark that user manually selected a frame
            self._manual_frame_selected = True

            # Update the canvas interface
            self.canvas_interface.set_current_frame(self.current_animation, frame_index)

            # Update the undo/redo manager with the current frame for frame-specific operations
            if (
                hasattr(self, 'parent_scene')
                and self.parent_scene
                and hasattr(self.parent_scene, 'undo_redo_manager')
            ):
                self.parent_scene.undo_redo_manager.set_current_frame(
                    self.current_animation,
                    frame_index,
                )

            # Only restart animation if it was playing before
            if was_playing:
                self.animated_sprite.play()
                self._manual_frame_selected = False
            else:
                # Keep it paused if it was already paused
                self.log.debug(
                    'Animation was paused, keeping it paused at frame %s',
                    frame_index,
                )

            self.dirty = 1
            self.log.debug(
                "Set frame to %s for animation '%s' (was_playing: %s)",
                frame_index,
                self.current_animation,
                was_playing,
            )

    def _should_track_frame_selection(self) -> bool:
        """Check if frame selection changes should be tracked for undo/redo.

        Returns:
            True if frame selection should be tracked.

        """
        if not (hasattr(self, 'parent_scene') and self.parent_scene):
            return False
        parent = self.parent_scene
        if not hasattr(parent, 'undo_redo_manager'):
            return False
        return not (
            self._loading_sprite
            or getattr(parent, 'applying_undo_redo', False)
            or parent.selection_recording_paused
        )

    def _selection_is_part_of_an_action(self) -> bool:
        """Whether a selection not recorded belongs to a load or an action (not to an undo).

        Returns:
            True while a sprite loads or the editor's selection recording is paused.

        """
        parent = self.parent_scene
        if parent is None or not hasattr(parent, 'undo_redo_manager'):
            return False
        return self._loading_sprite or parent.selection_recording_paused

    def show_frame(self, animation: str, frame: int) -> None:
        """Show a specific frame of the animated sprite."""
        self.log.debug('show_frame called: animation=%s, frame=%s', animation, frame)
        frames = self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
        if animation in frames and 0 <= frame < len(frames[animation]):
            self.current_animation = animation
            self.current_frame = frame
            self.log.debug(
                'Canvas updated: current_animation=%s, current_frame=%s',
                self.current_animation,
                self.current_frame,
            )

            # Update the animated sprite to the new animation and frame
            if animation != self.animated_sprite.current_animation:
                self.animated_sprite.set_animation(animation)
            self.animated_sprite.set_frame(frame)

            # Update the canvas interface
            self.canvas_interface.set_current_frame(animation, frame)

            # Update the undo/redo manager with the current frame for frame-specific operations
            # Only track frame selection if we're not in the middle of an undo/redo operation
            # or creating a frame (which has its own undo tracking)
            # Also don't track frame selection if we're in the middle of film strip operations
            if self._should_track_frame_selection():
                # Track frame selection as a film strip operation instead of global
                parent_scene = required(self.parent_scene, what='the parent scene')
                parent_scene.film_strip_operation_tracker.add_frame_selection(animation, frame)
            elif self._selection_is_part_of_an_action():
                # No undo step, but the next selection must go back to this frame (of the loaded
                # sprite, the new animation or frame, or the start-up selection), not to the frame
                # before it (BUGS.md #211 item 5)
                parent_scene = required(self.parent_scene, what='the parent scene')
                parent_scene.undo_redo_manager.set_current_frame(animation, frame)

            # Repaint the canvas with the new frame
            self.request_redraw()

            # Notify the parent scene about the frame change
            if hasattr(self, 'parent_scene') and self.parent_scene:
                self.log.debug(
                    'Notifying parent scene about frame change: %s[%s]',
                    animation,
                    frame,
                )
                self.parent_scene.film_strip_coordinator.update_film_strips_for_frame(
                    animation,
                    frame,
                )
            else:
                self.log.debug('No parent scene found to notify about frame change')

            # Get the frame data
            frame_obj = frames[animation][frame]
            if hasattr(frame_obj, 'get_pixel_data'):
                self.pixels = frame_obj.get_pixel_data()
            else:
                # Fallback to frame pixels if available
                self.pixels = getattr(
                    frame_obj,
                    'pixels',
                    [TRANSPARENCY_KEY_COLOR] * (self.pixels_across * self.pixels_tall),
                )

            # Mark the canvas dirty so it redraws
            self.dirty = 1

            # Notify parent scene to update film strips
            if hasattr(self, 'parent_scene') and self.parent_scene:
                self.parent_scene.film_strip_coordinator.update_film_strips_for_frame(
                    animation,
                    frame,
                )

            # Note: Live preview functionality is now integrated into the film strip

    def next_frame(self) -> None:
        """Move to the next frame in the current animation."""
        frames = self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
        if self.current_animation in frames:
            frame_list = frames[self.current_animation]
            self.current_frame = (self.current_frame + 1) % len(frame_list)
            self.show_frame(self.current_animation, self.current_frame)

            # Notify the parent scene about the frame change
            if hasattr(self, 'parent_scene') and self.parent_scene:
                self.log.debug(
                    'Notifying parent scene about frame change: %s[%s]',
                    self.current_animation,
                    self.current_frame,
                )
                self.parent_scene.film_strip_coordinator.switch_to_film_strip(
                    self.current_animation,
                    self.current_frame,
                )

    def previous_frame(self) -> None:
        """Move to the previous frame in the current animation."""
        frames = self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
        if self.current_animation in frames:
            frame_list = frames[self.current_animation]
            self.current_frame = (self.current_frame - 1) % len(frame_list)
            self.show_frame(self.current_animation, self.current_frame)

            # Notify the parent scene about the frame change
            if hasattr(self, 'parent_scene') and self.parent_scene:
                self.log.debug(
                    'Notifying parent scene about frame change: %s[%s]',
                    self.current_animation,
                    self.current_frame,
                )
                self.parent_scene.film_strip_coordinator.switch_to_film_strip(
                    self.current_animation,
                    self.current_frame,
                )

    def next_animation(self) -> None:
        """Move to the next animation that has frames."""
        self._step_animation(1)

    def previous_animation(self) -> None:
        """Move to the previous animation that has frames."""
        self._step_animation(-1)

    def _step_animation(self, step: int) -> None:
        """Move step animations along (wrapping), skipping animations with no frames.

        show_frame refuses an animation with no frames, so stepping onto one used to leave the
        canvas on the old animation while the film strip switched to the empty one (BUGS.md
        #138 item 6). If no other animation has frames, nothing changes.

        Args:
            step: 1 for the next animation, -1 for the previous one.

        """
        self.log.debug('Animation step %s, current_animation=%s', step, self.current_animation)
        frames = self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
        animations = list(frames.keys())
        if not animations:
            return
        current_index = animations.index(self.current_animation)
        for distance in range(1, len(animations)):
            target_index = (current_index + step * distance) % len(animations)
            target_animation = animations[target_index]
            if frames[target_animation]:
                break
        else:
            self.log.debug('No other animation has frames; staying on %s', self.current_animation)
            return

        # Preserve the current frame number, clamped to the target animation's last frame
        preserved_frame = min(self.current_frame, len(frames[target_animation]) - 1)
        self.log.debug(
            'Moving from animation %s (index %s) to %s (index %s), preserving frame %s',
            self.current_animation,
            current_index,
            target_animation,
            target_index,
            preserved_frame,
        )
        self.show_frame(target_animation, preserved_frame)

        # Notify the parent scene to switch film strips
        if hasattr(self, 'parent_scene') and self.parent_scene:
            self.log.debug('Notifying parent scene to switch to film strip %s', target_animation)
            self.parent_scene.film_strip_coordinator.switch_to_film_strip(
                target_animation,
                preserved_frame,
            )

    def handle_keyboard_event(self, key: int) -> None:
        """Handle keyboard navigation events."""
        self.log.debug('Keyboard event received: key=%s', key)

        if key == pygame.K_LEFT:
            self.log.debug('LEFT arrow pressed')
            self.previous_frame()
        elif key == pygame.K_RIGHT:
            self.log.debug('RIGHT arrow pressed')
            self.next_frame()
        elif key == pygame.K_UP:
            self.log.debug('UP arrow pressed')
            self.previous_animation()
        elif key == pygame.K_DOWN:
            self.log.debug('DOWN arrow pressed')
            self.next_animation()
        elif pygame.K_0 <= key <= pygame.K_9:
            # Handle 0-9 keys for frame selection
            frame_index = key - pygame.K_0
            self.log.debug('Number key %s pressed', frame_index)
            self.set_frame(frame_index)
        elif key == pygame.K_SPACE:
            # Toggle animation play/pause
            self.log.debug('SPACE key pressed')
            current_state = self.animated_sprite.is_playing
            self.log.debug('Current animation state: is_playing=%s', current_state)
            if self.animated_sprite.is_playing:
                self.animated_sprite.pause()
                self.log.debug('Animation paused')
            else:
                # Restart animation from current frame
                self.animated_sprite.play()
                self.log.debug('Animation restarted')
            self.log.debug('New animation state: is_playing=%s', self.animated_sprite.is_playing)

            # Note: Live preview functionality is now integrated into the film strip
        else:
            self.log.debug('Unhandled key: %s', key)

    @classmethod
    def from_file(  # ruff: ignore[too-many-arguments]
        cls,
        filename: str,
        *,
        x: int = 0,
        y: int = 0,
        pixels_across: int = 32,
        pixels_tall: int = 32,
        pixel_width: int = 16,
        pixel_height: int = 16,
        groups: pygame.sprite.LayeredDirty | None = None,  # type: ignore[type-arg]
    ) -> Self:
        """Create an AnimatedCanvasSprite from a file.

        Returns:
            AnimatedCanvasSprite: The newly created animated canvas sprite.

        Raises:
            ValueError: If the file does not contain animated sprite data.

        """
        # Load the animated sprite
        animated_sprite = SpriteFactory.load_sprite(filename=filename)

        if not hasattr(animated_sprite, 'frames'):
            msg = f'File {filename} does not contain animated sprite data'
            raise ValueError(msg)

        return cls(
            animated_sprite=animated_sprite,
            name='Animated Canvas',
            x=x,
            y=y,
            pixels_across=pixels_across,
            pixels_tall=pixels_tall,
            pixel_width=pixel_width,
            pixel_height=pixel_height,
            groups=groups,
        )

    def update_animation(self, dt: float) -> None:
        """Update the animated sprite with delta time."""
        self.animated_sprite.update(dt)

    @override
    def update(self) -> None:
        """Update the canvas sprite."""
        # Animation timing is handled by the scene's update_animation method

        # Rebuild the picture if dirty, and leave it marked: the group draws the new picture and
        # clears the mark (LayeredDirty.draw). Clearing it here kept the old picture on screen,
        # hidden while every scene marked every sprite dirty each frame
        if self.dirty or self._repaint_requested:
            self.force_redraw()

    def force_redraw(self) -> None:
        """Repaint the whole canvas now and mark it to be drawn, so its picture reaches the screen.

        The display draws only sprites marked dirty (LayeredDirty): a repaint left unmarked kept
        the old picture on the screen whenever nothing else marked the canvas that frame (holding
        M, O, the onion fader). An "always dirty" mark (2) is kept as it is. Code that changes the
        canvas asks with request_redraw() instead; this is the repaint itself, for the canvas's
        update() and the editor's last step of the frame.
        """
        self._repaint_requested = False
        self.image = self.canvas_renderer.force_redraw(self)
        mark_dirty_for_redraw(self)

    def request_redraw(self) -> None:
        """Ask for the canvas to be repainted in this frame, once, however many times it is asked.

        Marks the canvas and notes the request. Asked before the canvas updates (from an event),
        its update() repaints it; asked after (the editor's late steps: controller moves, the
        click timer, AI responses), the editor's last step of the frame does
        (repaint_if_requested). Either way the change reaches the screen in its own frame.
        """
        self._repaint_requested = True
        mark_dirty_for_redraw(self)

    def repaint_if_requested(self) -> None:
        """Repaint now if a repaint was asked for and not yet done (the editor's last step)."""
        if self._repaint_requested:
            self.force_redraw()

    @override
    def on_left_mouse_button_down_event(self, event: events.MouseButtonEvent) -> None:
        """Handle the left mouse button down event."""
        if self.rect.collidepoint(event.pos):
            x = int((event.pos[0] - self.rect.x) // self.pixel_width)
            y = int((event.pos[1] - self.rect.y) // self.pixel_height)

            # Mark that we're starting a potential drag operation
            self._drag_active = False  # Will be set to True on first drag event
            self._drag_pixels: dict[
                tuple[int, int],
                tuple[int, int, tuple[int, ...], tuple[int, ...]],
            ] = {}  # Track pixels changed during drag for batched updates

            # Check for control-click (flood fill mode)
            held_keys = current_input()
            is_control_click = held_keys.key_pressed(pygame.K_LCTRL) or held_keys.key_pressed(
                pygame.K_RCTRL
            )

            if is_control_click:
                # Flood fill mode
                self.log.info('Control-click detected - performing flood fill at (%s, %s)', x, y)
                self._flood_fill(x, y, self.brush_color)
            else:
                # Normal click mode
                # Mark that user is editing (manual frame selection)
                self._manual_frame_selected = True

                # Don't sync the canvas frame - keep it on the frame being edited
                # The canvas should stay on the current frame, only the live preview should animate

                # Use the interface to set the pixel
                self.canvas_interface.set_pixel_at(x, y, self.brush_color)

            # Repaint the canvas to show the changes
            self.request_redraw()

            # Note: Live preview functionality is now integrated into the film strip
        else:
            self.log.debug(
                'AnimatedCanvasSprite click missed - pos %s not in rect %s',
                event.pos,
                self.rect,
            )

    def _cache_drag_frame(self) -> None:
        """Cache the current frame reference for the active drag operation."""
        if hasattr(self, '_drag_frame'):
            return
        if (
            hasattr(self, 'animated_sprite')
            and hasattr(self, 'current_animation')
            and hasattr(self, 'current_frame')
            and self.current_animation in self.animated_sprite.frames
        ):
            self._drag_frame = self.animated_sprite._animations[self.current_animation][  # type: ignore[reportPrivateUsage]
                self.current_frame
            ]
        else:
            self._drag_frame = None

    def _get_old_pixel_color(self, pixel_num: int) -> tuple[int, ...]:
        """Get the old color at a pixel position, preferring frame data over canvas.

        Args:
            pixel_num: Linear pixel index.

        Returns:
            The pixel color tuple.

        """
        old_color = self.pixels[pixel_num]
        if self._drag_frame is None:
            return old_color

        # Fast path: directly access frame.pixels to avoid array copy
        if hasattr(self._drag_frame, 'pixels') and pixel_num < len(self._drag_frame.pixels):
            return self._drag_frame.pixels[pixel_num]

        # Fallback: use get_pixel_data() copy (rare)
        frame_pixels = self._drag_frame.get_pixel_data()
        return frame_pixels[pixel_num] if pixel_num < len(frame_pixels) else TRANSPARENCY_KEY_COLOR

    def _update_drag_frame_pixel(self, pixel_num: int, color: tuple[int, ...]) -> None:
        """Update a single pixel in the drag frame with optimized paths.

        Args:
            pixel_num: Linear pixel index.
            color: New color tuple.

        """
        if self._drag_frame is None:
            return

        # The frame's pixel list is written in place; its picture is rebuilt once this frame,
        # by rebuild_frame_painted_by_drag
        if hasattr(self._drag_frame, 'pixels'):
            if pixel_num < len(self._drag_frame.pixels):
                self._drag_frame.pixels[pixel_num] = color
            return

        # Fallback: slower get/set_pixel_data path
        frame_pixels = self._drag_frame.get_pixel_data()
        if pixel_num < len(frame_pixels):
            frame_pixels[pixel_num] = color
            self._drag_frame.set_pixel_data(frame_pixels)
            self._clear_surface_cache()

    def _clear_surface_cache(self) -> None:
        """Clear the surface cache entry for the current animation frame."""
        if hasattr(self, 'animated_sprite') and hasattr(self.animated_sprite, '_surface_cache'):
            cache_key = f'{self.current_animation}_{self.current_frame}'
            if cache_key in self.animated_sprite._surface_cache:  # type: ignore[reportPrivateUsage]
                del self.animated_sprite._surface_cache[cache_key]  # type: ignore[reportPrivateUsage]

    def _rebuild_frame_image_from_pixels(self, frame: SpriteFrame) -> None:
        """Rebuild a frame's image surface from its pixel data.

        Args:
            frame: The frame object with pixels and _image attributes.

        """
        if not (hasattr(frame, 'pixels') and hasattr(frame, 'image')):
            return

        # A new surface of the frame's own, built as a loaded frame's is, so it draws exactly
        # the pixels; a surface shared with a compiled sprite is left alone
        # (see glitchygames/sprites/compiled_sprites.py)
        frame.set_pixel_data(frame.pixels)

    def rebuild_frame_painted_by_drag(self) -> None:
        """Rebuild the dragged frame's picture once if a drag painted it since the last frame.

        The editor calls this every frame before its sprites update and draw
        (BitmapEditorScene.update), so however many drag events a frame holds, the frame's
        picture is rebuilt once and nothing is drawn from a picture behind its pixels: the film
        strip thumbnail and the frame's visible bounds show every painted pixel in the frame it
        was painted.
        """
        if not self._drag_frame_painted:
            return
        self._drag_frame_painted = False
        drag_frame = getattr(self, '_drag_frame', None)
        if drag_frame is not None:
            self._rebuild_frame_image_from_pixels(drag_frame)
        if self.parent_scene is not None:
            self.parent_scene.film_strip_coordinator._update_film_strips_for_pixel_update()  # type: ignore[reportPrivateUsage]

    @override
    def on_left_mouse_drag_event(self, event: events.MouseMotionEvent, trigger: object) -> None:
        """Handle mouse drag events.

        Paints the pixel into the canvas and the frame's pixel list; the frame's picture is
        rebuilt once a frame (rebuild_frame_painted_by_drag), and the stroke goes to undo as one
        change on button up.
        """
        if not self.rect.collidepoint(event.pos):
            return

        x = int((event.pos[0] - self.rect.x) // self.pixel_width)
        y = int((event.pos[1] - self.rect.y) // self.pixel_height)

        if not (0 <= x < self.pixels_across and 0 <= y < self.pixels_tall):
            return

        self._drag_active = True
        if not hasattr(self, '_drag_pixels'):
            self._drag_pixels = {}  # Already typed in on_left_mouse_button_down_event

        self._cache_drag_frame()

        pixel_key = (x, y)
        pixel_num = y * self.pixels_across + x

        brush_color = self.brush_color

        # Store pixel change with old color (only once per unique pixel during drag)
        if pixel_key not in self._drag_pixels:
            old_color = self._get_old_pixel_color(pixel_num)
            self._drag_pixels[pixel_key] = (x, y, old_color, brush_color)

        # Update pixel data for immediate visual feedback
        self.pixels[pixel_num] = brush_color

        # Update frame data immediately so renderer shows the change
        self._update_drag_frame_pixel(pixel_num, brush_color)

        # The canvas redraws this frame, and the frame's picture is rebuilt once before it is
        # drawn, however many drag events this frame holds (rebuild_frame_painted_by_drag)
        self._drag_frame_painted = True
        self.dirty = 1

    def _flush_batched_drag_pixels(self) -> None:
        """Apply all batched pixel changes from a drag operation to the sprite frame."""
        if not hasattr(self, 'animated_sprite'):
            return

        current_animation = self.current_animation
        current_frame_index = self.current_frame

        if current_animation not in self.animated_sprite.frames:
            return

        frame = self.animated_sprite._animations[current_animation][current_frame_index]  # type: ignore[reportPrivateUsage]
        frame_pixels = frame.get_pixel_data()

        for x, y, _old_color, new_color in self._drag_pixels.values():
            pixel_num = y * self.pixels_across + x
            if pixel_num < len(frame_pixels):
                frame_pixels[pixel_num] = new_color

        frame.set_pixel_data(frame_pixels)
        self._clear_surface_cache()

    def _sync_drag_frame_surface(self) -> None:
        """Sync the drag frame surface from pixels when fast-path was used."""
        if not (hasattr(self, '_drag_frame') and self._drag_frame is not None):
            return

        frame_obj = self._drag_frame
        if hasattr(frame_obj, 'pixels') and frame_obj.pixels:
            try:
                frame_obj.set_pixel_data(list(frame_obj.pixels))
            except (AttributeError, TypeError, ValueError) as sync_error:
                LOG.debug(f'Best-effort frame sync failed: {sync_error}')

    def _submit_drag_pixel_changes_to_undo(self) -> None:
        """Submit batched drag pixel changes to the undo/redo system."""
        if not (
            hasattr(self, 'parent_scene')
            and self.parent_scene
            and hasattr(self.parent_scene, 'canvas_operation_tracker')
            and not getattr(self.parent_scene, 'applying_undo_redo', False)
        ):
            return

        if not self._drag_pixels:
            return

        # Merge into the pending changes dict the click's pixel went into (through
        # canvas_interface.set_pixel_at), keeping each pixel's first old colour, so the click
        # and the drag become one stroke. The scene's submit takes the dict and drops the list
        # when the dict holds anything, so changes added to the list were lost (BUGS.md #101)
        if not hasattr(self.parent_scene, 'current_pixel_changes_dict'):
            self.parent_scene.current_pixel_changes_dict = {}
        pending_changes = self.parent_scene.current_pixel_changes_dict
        for pixel_key, (x, y, drag_old_color, new_color) in self._drag_pixels.items():
            first_old_color = (
                pending_changes[pixel_key][2] if pixel_key in pending_changes else drag_old_color
            )
            pending_changes[pixel_key] = (x, y, first_old_color, new_color)

        if hasattr(self.parent_scene, '_submit_pixel_changes_if_ready'):
            self.parent_scene._submit_pixel_changes_if_ready()  # type: ignore[reportPrivateUsage]

    def _cleanup_drag_state(self) -> None:
        """Clear all drag-related state (the button-up flush or sync has rebuilt the frame)."""
        self._drag_active = False
        self._drag_pixels = {}  # Already typed in on_left_mouse_button_down_event
        self._drag_frame_painted = False
        if hasattr(self, '_drag_frame'):
            del self._drag_frame

    @override
    def on_left_mouse_button_up_event(self, event: events.MouseButtonEvent) -> None:
        """Handle mouse button up - flush batched drag updates."""
        if not (hasattr(self, '_drag_active') and self._drag_active):
            return

        if hasattr(self, '_drag_pixels') and self._drag_pixels:
            self._flush_batched_drag_pixels()
            # The stroke goes to undo here; it used to be submitted only from the branch
            # below, where there are no drag pixels to submit (BUGS.md #101)
            self._submit_drag_pixel_changes_to_undo()
        else:
            self._sync_drag_frame_surface()

            self._update_animated_sprite_frame()

            if hasattr(self, 'parent_scene') and self.parent_scene:
                self.parent_scene.film_strip_coordinator._update_film_strips_for_pixel_update()  # type: ignore[reportPrivateUsage]

        self._cleanup_drag_state()
        self.dirty = 1

    @override
    def on_mouse_motion_event(self, event: events.MouseMotionEvent) -> None:
        """Handle mouse motion events."""
        if self.rect.collidepoint(event.pos):
            # Mouse is over canvas - set hover state
            if not self.is_hovered:
                self.is_hovered = True
                self.dirty = 1  # Mark for redraw to show canvas border
                # Hide mouse cursor when entering canvas
                pygame.mouse.set_visible(False)

            # Convert mouse position to pixel coordinates
            x = int((event.pos[0] - self.rect.x) // self.pixel_width)
            y = int((event.pos[1] - self.rect.y) // self.pixel_height)

            # Check if the coordinates are within valid range
            if 0 <= x < self.pixels_across and 0 <= y < self.pixels_tall:
                # Outline the hovered pixel; motion within the pixel already outlined changes
                # nothing, so it does not redraw the canvas
                if self.hovered_pixel != (x, y):
                    self.hovered_pixel = (x, y)
                    self.dirty = 1

            # Mouse is over canvas but outside pixel grid - clear pixel hover
            elif hasattr(self, 'hovered_pixel') and self.hovered_pixel is not None:
                self.hovered_pixel = None
                self.dirty = 1  # Mark for redraw to remove pixel hover effect
        else:
            # Mouse is outside canvas - clear all hover effects
            if self.is_hovered:
                self.is_hovered = False
                self.dirty = 1  # Mark for redraw to remove canvas border
                # Show mouse cursor when leaving canvas
                pygame.mouse.set_visible(True)

            if hasattr(self, 'hovered_pixel') and self.hovered_pixel is not None:
                self.hovered_pixel = None
                self.dirty = 1  # Mark for redraw to remove pixel hover effect

    def on_pixel_update_event(self, _event: events.HashableEvent, trigger: object) -> None:
        """Handle pixel update events."""
        if hasattr(trigger, 'pixel_number'):
            pixel_num: int = trigger.pixel_number  # type: ignore[union-attr] # ty: ignore[invalid-assignment]
            new_color: tuple[int, ...] = trigger.pixel_color  # type: ignore[union-attr] # ty: ignore[missing-attribute]

            self.pixels[pixel_num] = new_color
            self.dirty = 1

            # Notify parent scene to update film strips
            if hasattr(self, 'parent_scene') and self.parent_scene:
                self.parent_scene.film_strip_coordinator._update_film_strips_for_pixel_update()  # type: ignore[reportPrivateUsage]

            # Update the animated sprite's frame data
            self._update_animated_sprite_frame()

    def on_mouse_leave_window_event(self, event: events.HashableEvent) -> None:
        """Handle mouse leaving window event."""

    def on_mouse_enter_sprite_event(self, event: events.HashableEvent) -> None:
        """Handle mouse entering canvas."""

    def on_mouse_exit_sprite_event(self, event: events.HashableEvent) -> None:
        """Handle mouse exiting canvas."""

    def _sync_all_frames_pixel_data(self) -> None:
        """Ensure all frames have their pixel data synchronized from pixels to surface.

        This is critical before saving because get_pixel_data() may read from
        frame.pixels if it exists, but we need to ensure _image is also up to date.

        For frames that don't have pixels attribute, we extract from _image first,
        then sync to ensure consistency.

        CRITICAL: If ANY frame has alpha pixels, normalize ALL frames to RGBA format
        to ensure consistent color map matching during save.
        """
        try:
            # Sync frames using ONLY the raw pixel data in memory
            # Don't extract from _image - just use frame.pixels if it exists
            # set_pixel_data() will update _image to match pixels
            for frames in self.animated_sprite._animations.values():  # type: ignore[reportPrivateUsage]
                for frame in frames:
                    self._sync_frame_pixel_data(frame)
        except (AttributeError, KeyError, TypeError) as sync_error:
            # Best-effort sync; continue even if some frames fail
            LOG.debug(f'Best-effort pixel-to-surface sync failed: {sync_error}')

    @staticmethod
    def _sync_frame_pixel_data(frame: SpriteFrame) -> None:
        """Sync one frame's in-memory pixels to its surface, best-effort.

        A frame that cannot be updated is logged and skipped, so the other frames still sync.

        Args:
            frame: The frame to sync.

        """
        try:
            # Only sync if frame already has pixels in memory
            # Don't extract from _image - use the raw pixel data we have
            if hasattr(frame, 'pixels') and frame.pixels:
                # Just sync pixels to surface - set_pixel_data updates _image to match
                # pixels
                # This ensures _image matches what's in frame.pixels
                frame.set_pixel_data(list(frame.pixels))
            # If frame doesn't have pixels, leave it alone.
            # It will extract from _image via get_pixel_data() when needed,
            # preserving original indexed colors.
        except (AttributeError, TypeError, ValueError) as frame_sync_error:
            # Best-effort sync; continue if frame cannot be updated
            LOG.debug(f'Best-effort frame sync failed: {frame_sync_error}')

    def on_save_file_event(self, filename: str) -> None:
        """Handle save file events.

        Raises:
            OSError: If an I/O error occurs while saving.
            ValueError: If the sprite data is invalid for saving.
            KeyError: If a required key is missing during serialization.

        """
        self.log.info('Starting save to file: %s', filename)
        # Every save failure is logged here, then re-raised for the caller to report
        try:
            self._save_to_file(filename)
        except OSError, ValueError, KeyError:
            self.log.exception('Error saving file')
            raise

    def _save_to_file(self, filename: str) -> None:
        """Save the animated sprite to a file, as a static sprite when it has one frame.

        Args:
            filename: The file to save to; its extension picks the format.

        """
        # CRITICAL: Sync all frame pixel data before saving
        # This ensures that any direct modifications to frame.pixels during drag
        # are properly reflected in the frame surface, which get_pixel_data() may read from
        self._sync_all_frames_pixel_data()

        # Detect file format from extension
        file_format = detect_file_format(filename)
        self.log.info('Detected file format: %s', file_format)

        # Check if this is a single-frame animation (converted from static sprite)
        if self._is_single_frame_animation():
            self.log.info('Detected single-frame animation, saving as static sprite')
            self._save_as_static_sprite(filename, file_format)
        else:
            # Use the interface-based save method for multi-frame animations
            self.sprite_serializer.save(
                self.animated_sprite,  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
                filename=filename,
                file_format=file_format,
            )

    def get_canvas_interface(self) -> AnimatedCanvasInterface:
        """Get the canvas interface for external access.

        Returns:
            AnimatedCanvasInterface: The canvas interface.

        """
        return self.canvas_interface

    def get_sprite_serializer(self) -> AnimatedSpriteSerializer:
        """Get the sprite serializer for external access.

        Returns:
            AnimatedSpriteSerializer: The sprite serializer.

        """
        return self.sprite_serializer

    def get_canvas_renderer(self) -> AnimatedCanvasRenderer:
        """Get the canvas renderer for external access.

        Returns:
            AnimatedCanvasRenderer: The canvas renderer.

        """
        return self.canvas_renderer

    def on_load_file_event(
        self, event: events.HashableEvent | str, _trigger: object = None
    ) -> None:
        """Handle load file event for animated sprites (its ``text`` is the file, or the file)."""
        self.log.debug('=== Starting on_load_file_event for animated sprite ===')
        LOG.debug(f'DEBUG: Canvas on_load_file_event called with event: {event}')
        # A load is a file boundary: any failure is shown to the user instead of crashing
        try:
            self._load_file_into_canvas(event)
        except FileNotFoundError as e:
            self.log.exception('File not found')
            # Show user-friendly error message instead of crashing
            self._show_load_message(f'Error: File not found - {e}')
        except (OSError, ValueError, KeyError, TypeError, AttributeError, pygame.error) as e:
            # One record: log.exception already carries the type and traceback (BUGS.md #178 item 5)
            self.log.exception('Error in on_load_file_event for animated sprite')
            # Show user-friendly error message instead of crashing
            self._show_load_message(f'Error loading sprite: {e}')

    def _load_file_into_canvas(self, event: events.HashableEvent | str) -> None:
        """Load a sprite file and make it the canvas's animated sprite.

        Args:
            event: The load event (its ``text`` is the filename), or the filename itself.

        """
        filename = event if isinstance(event, str) else event.text
        LOG.debug(f'DEBUG: Loading sprite from filename: {filename}')

        # Load the sprite from file
        loaded_sprite = self._load_sprite_from_file(filename)

        # Set the loaded sprite as the current animated sprite. A pan gesture of the
        # previous sprite must not carry over: its frames are gone.
        self.animated_sprite = loaded_sprite
        self.end_panning()

        self._loading_sprite = True
        try:
            # Check if canvas needs resizing and resize if necessary
            self._check_and_resize_canvas(loaded_sprite)

            # Set up animation state
            self._setup_animation_state(loaded_sprite)

            # Update UI components
            self._update_ui_components(loaded_sprite)

            # Finalize the loading process
            self._finalize_sprite_loading(loaded_sprite, filename)
        finally:
            self._loading_sprite = False
            # The undo history belongs to the previous sprite: its steps (keyed by animation
            # name and frame index) would be applied to the loaded one (BUGS.md #150). It is
            # cleared once the load is done, so the frame selections the load itself recorded
            # go too, and whenever the sprite was replaced, even if a later step failed.
            if self.parent_scene:
                self.parent_scene.start_new_undo_history()

    def _show_load_message(self, message: str) -> None:
        """Show a load message in the editor's debug text box, where a successful load reports.

        Load errors used to go to ``self.parent``, which the editor never sets, so they were
        never shown (BUGS.md #110 item 1).

        Args:
            message: The message to show.

        """
        parent_scene = getattr(self, 'parent_scene', None)
        if parent_scene is not None and hasattr(parent_scene, 'debug_text'):
            parent_scene.debug_text.text = message

    def _load_sprite_from_file(self, filename: str) -> AnimatedSprite:
        """Load an animated sprite from a file.

        Args:
            filename: Path to the sprite file to load

        Returns:
            Loaded AnimatedSprite instance

        Raises:
            ValueError: If PNG conversion fails or other loading errors occur.

        """
        self.log.debug('Loading animated sprite from %s', filename)

        # Check if this is a PNG file and convert it first
        if filename.lower().endswith('.png'):
            self.log.info('PNG file detected - converting to bitmappy format first')
            # The conversion lives on the editor's file I/O delegate, not the canvas
            # (BUGS.md #89: the canvas called a method it never had)
            parent_scene = getattr(self, 'parent_scene', None)
            if parent_scene is None:
                msg = 'Cannot convert a PNG: the canvas has no editor to convert it with'
                raise ValueError(msg)
            converted_toml_path = parent_scene._file_io._convert_png_to_bitmappy(filename)
            if converted_toml_path:
                filename = converted_toml_path
                self.log.info('Using converted TOML file: %s', filename)
            else:
                msg = 'Failed to convert PNG to bitmappy format'
                raise ValueError(msg)

        # Detect file format and load the sprite
        file_format = detect_file_format(filename)
        self.log.debug('Detected file format: %s', file_format)

        # Create a new animated sprite and load it
        loaded_sprite = AnimatedSprite()
        loaded_sprite.load(filename)
        if not loaded_sprite._animations:  # type: ignore[reportPrivateUsage]
            # Nothing to draw (no pixels, or only blank ones): keep the canvas's sprite rather
            # than resize to 0x0, which divides by zero
            msg = f'{filename} has no pixels to draw'
            raise ValueError(msg)

        # Debug: Check what was loaded
        self.log.debug('Loaded sprite has _animations: %s', hasattr(loaded_sprite, '_animations'))
        self.log.debug('Loaded sprite _animations: %s', list(loaded_sprite._animations.keys()))  # type: ignore[reportPrivateUsage]
        self.log.debug('Loaded sprite current_animation: %s', loaded_sprite.current_animation)
        self.log.debug('Loaded sprite is_playing: %s', loaded_sprite.is_playing)

        return loaded_sprite

    def _check_and_resize_canvas(self, loaded_sprite: AnimatedSprite) -> None:
        """Check if canvas needs resizing and resize if necessary.

        Args:
            loaded_sprite: The loaded sprite to check dimensions against

        """
        # Check if the loaded sprite has different dimensions than the canvas
        if (
            loaded_sprite._animations  # type: ignore[reportPrivateUsage]
            and loaded_sprite.current_animation in loaded_sprite._animations  # type: ignore[reportPrivateUsage]
        ):
            first_frame = loaded_sprite._animations[loaded_sprite.current_animation][0]  # type: ignore[reportPrivateUsage]
            sprite_width, sprite_height = first_frame.get_size()
            self.log.debug('Loaded sprite dimensions: %sx%s', sprite_width, sprite_height)
            self.log.debug('Canvas dimensions: %sx%s', self.pixels_across, self.pixels_tall)

            # If sprite has different dimensions than canvas, resize canvas to match
            if sprite_width != self.pixels_across or sprite_height != self.pixels_tall:
                self.log.info(
                    'Resizing canvas from %sx%s to %sx%s',
                    self.pixels_across,
                    self.pixels_tall,
                    sprite_width,
                    sprite_height,
                )
                self._resize_canvas_to_sprite_size(sprite_width, sprite_height)
        else:
            # No frames or animation - but the animated sprite loader already converted it
            self.log.info('Using already-converted animated sprite from static sprite')

            # Check if we need to resize the canvas
            if hasattr(loaded_sprite, 'get_size'):
                sprite_size = cast(
                    'tuple[int, int]',
                    loaded_sprite.get_size(),  # type: ignore[union-attr] # ty: ignore[not-callable]
                )
                sprite_width, sprite_height = sprite_size
                self.log.debug('Static sprite dimensions: %sx%s', sprite_width, sprite_height)
                self.log.debug('Canvas dimensions: %sx%s', self.pixels_across, self.pixels_tall)

                # If sprite has different dimensions than canvas, resize canvas to match
                if sprite_width != self.pixels_across or sprite_height != self.pixels_tall:
                    self.log.info(
                        'Resizing canvas from %sx%s to %sx%s',
                        self.pixels_across,
                        self.pixels_tall,
                        sprite_width,
                        sprite_height,
                    )
                    self._resize_canvas_to_sprite_size(sprite_width, sprite_height)

    def _update_ui_components(self, loaded_sprite: AnimatedSprite) -> None:
        """Update UI components after loading a sprite.

        Args:
            loaded_sprite: The loaded sprite to update UI components with

        """
        # The film strips are rebuilt by the parent scene's film strip coordinator
        # (on_sprite_loaded below)

        # Notify parent scene about sprite load
        LOG.debug(
            f'DEBUG: Checking callbacks - hasattr(parent_scene): {hasattr(self, "parent_scene")},'
            f' hasattr(on_sprite_loaded): {hasattr(self, "on_sprite_loaded")}',
        )
        if hasattr(self, 'parent_scene') and self.parent_scene:
            self.log.debug('Calling parent scene _on_sprite_loaded')
            LOG.debug('DEBUG: Calling parent scene _on_sprite_loaded')
            self.parent_scene.film_strip_coordinator.on_sprite_loaded(loaded_sprite)
        elif hasattr(self, 'on_sprite_loaded') and self.on_sprite_loaded:  # type: ignore[attr-defined]
            self.log.debug('Calling on_sprite_loaded callback')
            LOG.debug('DEBUG: Calling on_sprite_loaded callback')
            self.on_sprite_loaded(loaded_sprite)  # type: ignore[attr-defined] # ty: ignore[not-callable]
        else:
            LOG.debug(
                'DEBUG: No callback found - hasattr(parent_scene):'
                f' {hasattr(self, "parent_scene")}, hasattr(on_sprite_loaded):'
                f' {hasattr(self, "on_sprite_loaded")}',
            )
            self.log.debug('No parent scene or callback found')

    def _setup_animation_state(self, loaded_sprite: AnimatedSprite) -> None:
        """Set up animation state after loading a sprite.

        Args:
            loaded_sprite: The loaded sprite to set up animation for

        """
        # Update the canvas sprite's current animation to match the loaded sprite
        self.current_animation = loaded_sprite.current_animation
        self.log.debug('Updated canvas animation to: %s', self.current_animation)

        # Debug: Print available animations
        available_animations = (
            list(loaded_sprite._animations.keys()) if hasattr(loaded_sprite, '_animations') else []  # type: ignore[reportPrivateUsage]
        )
        self.log.info('AVAILABLE ANIMATIONS: %s', available_animations)
        self.log.info("CURRENT CANVAS ANIMATION: '%s'", self.current_animation)

        # Start the animation after loading
        if loaded_sprite.current_animation:
            # Ensure looping is enabled before starting
            loaded_sprite._is_looping = True  # type: ignore[reportPrivateUsage]
            loaded_sprite.play()
            self.log.debug(
                "Started animation '%s' using play() method",
                loaded_sprite.current_animation,
            )
            # Verify animation state immediately after starting
            self.log.debug(
                'Animation state after play(): is_playing=%s, is_looping=%s, current_frame=%s',
                loaded_sprite.is_playing,
                loaded_sprite.is_looping,
                loaded_sprite.current_frame,
            )

    def reset_onion_skinning(self) -> None:
        """Start the canvas sprite's onion skinning afresh, as every opened or new sprite does.

        No frame is marked and onion skinning is turned off, so the first O shows it; no mark of
        a previous sprite is kept (``OnionSkinningManager.reset_for_sprite``), and the marks
        follow this sprite's frames (``follow_frames``). File >
        Load, the Load dialog, a dropped file or PNG and an AI sprite all finish here
        (``_finalize_sprite_loading``); a new canvas calls it too.
        """
        from .onion_skinning import get_onion_skinning_manager

        onion_manager = get_onion_skinning_manager()
        onion_manager.reset_for_sprite(
            frame_counts={
                animation: len(frames)
                for animation, frames in self.animated_sprite.animations.items()
            }
        )
        # Marks stay on their frames whatever inserts, deletes or moves frames from here on
        onion_manager.follow_frames(source=self.animated_sprite)

    def _finalize_sprite_loading(self, loaded_sprite: AnimatedSprite, filename: str) -> None:
        """Finalize sprite loading process.

        Args:
            loaded_sprite: The loaded sprite
            filename: The filename that was loaded

        """
        # The sprite's own onion skinning, never the previous sprite's marks
        self.reset_onion_skinning()

        # Now copy the sprite data to canvas with the correct animation
        self._copy_sprite_to_canvas()
        self.request_redraw()

        self.log.info('Successfully loaded animated sprite from %s', filename)

        # Update AI textbox with sprite description or default prompt
        self.log.debug('Checking parent and debug_text access...')
        self.log.debug("hasattr(self, 'parent_scene'): %s", hasattr(self, 'parent_scene'))
        if hasattr(self, 'parent_scene'):
            self.log.debug(
                "hasattr(self.parent_scene, 'debug_text'): %s",
                hasattr(self.parent_scene, 'debug_text'),
            )
            self.log.debug('self.parent_scene type: %s', type(self.parent_scene))

        if (
            hasattr(self, 'parent_scene')
            and self.parent_scene is not None
            and hasattr(self.parent_scene, 'debug_text')
        ):
            # Get description from loaded sprite, or use default prompt if empty
            description = getattr(loaded_sprite, 'description', '')
            self.log.debug("Loaded sprite description: '%s'", description)
            self.log.debug(
                'Description is not empty: %s', bool(description and description.strip())
            )
            if description and description.strip():
                self.log.info("Setting AI textbox to description: '%s'", description)
                self.parent_scene.debug_text.text = description
            else:
                self.log.info('Setting AI textbox to default prompt')
                self.parent_scene.debug_text.text = (
                    'Enter a description of the sprite you want to create:'
                )
            self.parent_scene.debug_text.text += pixel_row_repair_notice(loaded_sprite)
        else:
            self.log.warning('Cannot access parent or debug_text - description not updated')

    def _resize_canvas_to_sprite_size(self, sprite_width: int, sprite_height: int) -> None:
        """Resize the canvas to match the sprite dimensions, fitted to the scene's own screen.

        Raises:
            RuntimeError: There is no screen yet (no display and no render target).

        """
        self.log.debug('Resizing canvas to %sx%s', sprite_width, sprite_height)

        # Update canvas dimensions
        self.pixels_across = sprite_width
        self.pixels_tall = sprite_height

        # The scene's own screen: the window, or a render target when Bitmappy runs inside another
        # game (an Arcade tile), where pygame.display.get_surface() is the host's window
        screen = display_surface()
        if screen is None:
            message = 'Bitmappy has no screen: display_surface() is None (no display, no target)'
            raise RuntimeError(message)
        screen_width = screen.get_width()
        screen_height = screen.get_height()

        # Recalculate pixel dimensions to fit the screen
        available_height = screen_height - 80 - 24  # Adjust for bottom margin and menu bar
        # ===== DEBUG: CANVAS SIZING CALCULATIONS =====
        LOG.debug('===== DEBUG: CANVAS SIZING CALCULATIONS =====')
        LOG.debug(f'Screen: {screen_width}x{screen_height}, Sprite: {sprite_width}x{sprite_height}')
        LOG.debug(f'Available height: {available_height}')
        LOG.debug(f'Height constraint: {available_height // sprite_height}')
        LOG.debug(f'Width constraint: {(screen_width * 1 // 2) // sprite_width}')
        LOG.debug(f'320x320 constraint: {320 // max(sprite_width, sprite_height)}')

        # For large sprites (128x128), ensure we get at least 2x2 pixel size
        if sprite_width >= LARGE_SPRITE_DIMENSION and sprite_height >= LARGE_SPRITE_DIMENSION:
            pixel_size = MIN_PIXEL_DISPLAY_SIZE  # Force 2x2 pixel size for 128x128
            LOG.debug('*** FORCING 2x2 pixel size for 128x128 sprite ***')
        else:
            pixel_size = min(
                available_height // sprite_height,
                (screen_width * 1 // 2) // sprite_width,
                # Maximum canvas size constraint: 320x320
                320 // max(sprite_width, sprite_height),
            )
            LOG.debug(f'Calculated pixel_size: {pixel_size}')
        # Ensure minimum pixel size of 1x1
        pixel_size = max(pixel_size, 1)

        LOG.debug(f'Final pixel_size: {pixel_size}')
        LOG.debug(f'Canvas will be: {sprite_width * pixel_size}x{sprite_height * pixel_size}')
        LOG.debug('===== END DEBUG =====\n')

        # Update pixel dimensions
        self.pixel_width = pixel_size
        self.pixel_height = pixel_size

        # Create new pixel arrays
        self.pixels = [TRANSPARENCY_KEY_COLOR] * (
            sprite_width * sprite_height
        )  # Initialize with magenta

        # Update surface dimensions
        actual_width = sprite_width * pixel_size
        actual_height = sprite_height * pixel_size
        LOG.debug('===== DEBUG: SURFACE CREATION =====')
        LOG.debug(f'Creating surface: {actual_width}x{actual_height}')
        LOG.debug(f'pixel_size: {pixel_size}, sprite: {sprite_width}x{sprite_height}')
        self.image = pygame.Surface((actual_width, actual_height))
        LOG.debug('Surface created successfully')
        LOG.debug('===== END DEBUG =====\n')
        self.rect = self.image.get_rect(x=self.rect.x, y=self.rect.y)

        # The new size is this canvas's own (pixels_across / pixels_tall, set above); a resize
        # no longer sets the class-wide AnimatedCanvasSprite.WIDTH / HEIGHT, which every canvas
        # shared and nothing read (BUGS.md #110 item 2).

        # Update AI sprite positioning after canvas resize
        if hasattr(self, 'parent_scene') and self.parent_scene:
            self.parent_scene._update_ai_sprite_position()  # type: ignore[reportPrivateUsage]

        self.log.info(
            'Canvas resized to %sx%s with pixel size %s',
            sprite_width,
            sprite_height,
            pixel_size,
        )

    def _is_single_frame_animation(self) -> bool:
        """Check if this is a single-frame animation (converted from static sprite).

        Returns:
            bool: True if the condition is met, False otherwise.

        """
        if not hasattr(self, 'animated_sprite') or not self.animated_sprite:
            return False

        # Check if there's only one animation with one frame
        if hasattr(self.animated_sprite, '_animations') and self.animated_sprite._animations:  # type: ignore[reportPrivateUsage]
            animations = list(self.animated_sprite._animations.keys())  # type: ignore[reportPrivateUsage]
            if len(animations) == 1 and len(self.animated_sprite._animations[animations[0]]) == 1:  # type: ignore[reportPrivateUsage]
                return True

        return False

    def _save_as_static_sprite(self, filename: str, file_format: str) -> None:
        """Save a single-frame animation as a static sprite.

        Raises:
            ValueError: If there is no animated sprite, no animations, or no frames to save.

        """
        if not hasattr(self, 'animated_sprite') or not self.animated_sprite:
            msg = 'No animated sprite to save'
            raise ValueError(msg)

        # Get the single frame
        animations = list(self.animated_sprite._animations.keys())  # type: ignore[reportPrivateUsage]
        if not animations:
            msg = 'No animations found'
            raise ValueError(msg)

        animation_name = animations[0]
        frames = self.animated_sprite._animations[animation_name]  # type: ignore[reportPrivateUsage]
        if not frames:
            msg = 'No frames found in animation'
            raise ValueError(msg)

        frame = frames[0]  # Get the first (and only) frame

        # Create an AnimatedSprite from the frame (since everything is AnimatedSprite now)
        # Create a new AnimatedSprite with the frame data
        animated_sprite = AnimatedSprite()

        # Set up the frame data using the sprite's name or a default
        animation_name = getattr(frame, 'name', 'frame') or 'frame'
        animated_sprite._animations = {animation_name: [frame]}  # type: ignore[reportPrivateUsage]
        animated_sprite.frame_manager.current_animation = animation_name
        animated_sprite.frame_manager.current_frame = 0

        # Preserve every sprite-level field the writer saves: name, description, frame_anchor,
        # the sprite-level hitbox, transitions and the original color glyphs
        animated_sprite.copy_sprite_metadata_from(self.animated_sprite)

        # Update the sprite's image to match the frame
        # One copy: frame.image would copy a shared surface before this copy did
        animated_sprite.image = frame.read_only_image.copy()
        animated_sprite.rect = animated_sprite.image.get_rect()

        # Save using the animated sprite's save method
        animated_sprite.save(filename, file_format)
        self.log.info('Saved single-frame animation as static sprite to %s', filename)

    def _copy_sprite_to_canvas(self) -> None:
        """Copy the current frame of the animated sprite to the canvas."""
        # Get the current frame pixels from the animated sprite
        current_frame_pixels = self._get_current_frame_pixels()
        if current_frame_pixels:
            # Copy the pixels to the canvas
            self.pixels = current_frame_pixels.copy()  # ty: ignore[invalid-assignment]
            self.dirty = 1  # Mark canvas as dirty for redraw
            self.log.debug('Copied %s pixels to canvas', len(current_frame_pixels))
            self.log.debug(
                'Canvas pixels after copy: %s',
                self.pixels[:5] if self.pixels else 'None',
            )
        else:
            self.log.warning('No current frame pixels to copy to canvas')

    def _build_surface_from_canvas_pixels(self) -> pygame.Surface:
        """Build a pygame Surface from current canvas pixel data.

        Returns:
            A new Surface with canvas pixels rendered, with alpha support.

        """
        surface = pygame.Surface((self.pixels_across, self.pixels_tall), pygame.SRCALPHA)
        for y in range(self.pixels_tall):
            for x in range(self.pixels_across):
                pixel_num = y * self.pixels_across + x
                if pixel_num >= len(self.pixels):
                    continue
                # Every pixel as it is: alpha 0 is transparent in the frame's image
                surface.set_at((x, y), self.pixels[pixel_num])
        return surface

    def _update_animated_sprite_frame(self) -> None:
        """Update the animated sprite's current frame with canvas data."""
        current_anim = self.current_animation
        current_frame = self.current_frame

        if not (
            current_anim
            and current_frame is not None  # type: ignore[reportUnnecessaryComparison]
            and current_anim in self.animated_sprite._animations  # type: ignore[reportPrivateUsage]
            and 0 <= current_frame < len(self.animated_sprite._animations[current_anim])  # type: ignore[reportPrivateUsage]
            and hasattr(self.animated_sprite._animations[current_anim][current_frame], 'image')  # type: ignore[reportPrivateUsage]
        ):
            return

        frame = self.animated_sprite._animations[current_anim][current_frame]  # type: ignore[reportPrivateUsage]
        frame.image = self._build_surface_from_canvas_pixels()

        if hasattr(self, 'parent_scene') and self.parent_scene:
            self.parent_scene.film_strip_coordinator.update_film_strips_for_animated_sprite_update()

    def get_canvas_surface(self) -> pygame.Surface:
        """Get the current canvas surface for the film strip.

        Returns:
            pygame.Surface: The canvas surface.

        """
        # Create a surface from the current canvas pixels with alpha support
        surface = pygame.Surface((self.pixels_across, self.pixels_tall), pygame.SRCALPHA)
        for y in range(self.pixels_tall):
            for x in range(self.pixels_across):
                pixel_num = y * self.pixels_across + x
                if pixel_num < len(self.pixels):
                    # Every pixel as it is: alpha 0 is transparent in the film strip
                    surface.set_at((x, y), self.pixels[pixel_num])
        return surface

    def _flood_fill(
        self,
        start_x: int,
        start_y: int,
        fill_color: tuple[int, int, int] | tuple[int, int, int, int],
    ) -> None:
        """Perform flood fill algorithm starting from the given coordinates.

        Args:
            start_x: Starting X coordinate
            start_y: Starting Y coordinate
            fill_color: Color to fill with

        """
        # Check bounds
        if not (0 <= start_x < self.pixels_across and 0 <= start_y < self.pixels_tall):
            self.log.warning('Flood fill coordinates out of bounds: (%s, %s)', start_x, start_y)
            return

        # Get the target color (the color we're replacing)
        target_color = self.canvas_interface.get_pixel_at(start_x, start_y)

        # If target color is the same as fill color, no work needed
        if target_color == fill_color:
            self.log.info('Target color same as fill color, no flood fill needed')
            return

        self.log.info(
            'Flood fill: replacing %s with %s starting at (%s, %s)',
            target_color,
            fill_color,
            start_x,
            start_y,
        )

        # Use iterative flood fill with a stack to avoid recursion depth issues
        stack = [(start_x, start_y)]
        filled_pixels = 0

        while stack:
            x, y = stack.pop()

            # Check bounds and color match
            if (
                0 <= x < self.pixels_across
                and 0 <= y < self.pixels_tall
                and self.canvas_interface.get_pixel_at(x, y) == target_color
            ):
                # Fill this pixel
                self.canvas_interface.set_pixel_at(x, y, fill_color)
                filled_pixels += 1

                # Add adjacent pixels to stack (4-connected)
                stack.extend([
                    (x + 1, y),  # Right
                    (x - 1, y),  # Left
                    (x, y + 1),  # Down
                    (x, y - 1),  # Up
                ])

        self.log.info('Flood fill completed: filled %s pixels', filled_pixels)
