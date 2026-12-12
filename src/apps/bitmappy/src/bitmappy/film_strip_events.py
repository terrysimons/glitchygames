"""Film strip event handling delegate.

This module contains all event/interaction methods for the FilmStripWidget,
including click handling, hover handling, keyboard input, frame selection,
copy/paste, tab click handling, onion skinning toggles, frame insertion,
and frame removal.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pygame

from glitchygames import clock
from glitchygames.checks import required

if TYPE_CHECKING:
    from bitmappy.film_strip import (
        FilmStripWidget,
        FilmTabWidget,
    )
    from glitchygames.events.base import KeyEvent
    from glitchygames.sprites import SpriteFrame

ANIMATION_NAME_MAX_LENGTH = 50

LOG = logging.getLogger('game.tools.film_strip')


class FilmStripEventHandler:  # ruff: ignore[too-many-public-methods]
    """Delegate providing event/interaction methods for FilmStripWidget."""

    def __init__(self, widget: FilmStripWidget) -> None:
        """Initialize the event handler delegate.

        Args:
            widget: The parent FilmStripWidget instance.

        """
        self.widget = widget

    def set_current_frame(self, animation: str, frame: int) -> None:
        """Set the current animation and selected frame."""
        if (
            self.widget.animated_sprite
            and animation in self.widget.animated_sprite.animations
            and 0 <= frame < len(self.widget.animated_sprite.animations[animation])
        ):
            LOG.debug(
                'FilmStripWidget: Setting selected frame to %s, %s',
                animation,
                frame,
            )
            self.widget.current_animation = animation
            self.widget.selected_frame = frame  # Update the selected frame (static thumbnails)
            # Mark as dirty to trigger preview update
            self.widget.mark_dirty()
            LOG.debug(
                'FilmStripWidget: Selected frame is now %s, %s',
                self.widget.current_animation,
                self.widget.selected_frame,
            )

            # Notify parent scene about the selection change
            if hasattr(self.widget, 'parent_scene') and self.widget.parent_scene:
                self.widget.parent_scene.on_film_strip_frame_selected(self.widget, animation, frame)

    def handle_click(  # ruff: ignore[too-many-return-statements]
        self,
        pos: tuple[int, int],
        *,
        is_right_click: bool = False,
        is_shift_click: bool = False,
    ) -> tuple[str, int] | None:
        """Handle a click on the film strip.

        Returns:
            tuple[str, int] | None: The result.

        """
        LOG.debug(
            'FilmStripWidget: handle_click called with position %s, right_click=%s, shift_click=%s',
            pos,
            is_right_click,
            is_shift_click,
        )
        LOG.debug(
            'FilmStripWidget: frame_layouts has %s entries',
            len(self.widget.frame_layouts),
        )

        # First check if a removal button was clicked
        if self.handle_removal_button_click(pos):
            LOG.debug(
                'FilmStripWidget: Removal button was clicked, not processing frame click',
            )
            return None  # Removal button was clicked, don't process frame click

        # Check if a tab was clicked
        if self.handle_tab_click(pos):
            LOG.debug('FilmStripWidget: Tab was clicked, not processing frame click')
            return None  # Tab was clicked, don't process frame click

        # Check if clicking on a frame
        clicked_frame = self.widget.layout.get_frame_at_position(pos)
        if clicked_frame:
            animation, frame_idx = clicked_frame
            # Use this film strip's animation name instead of the frame's animation name
            # since each film strip represents a specific animation
            strip_animation = (
                next(iter(self.widget.animated_sprite.animations.keys()))
                if self.widget.animated_sprite and self.widget.animated_sprite.animations
                else animation
            )

            # Handle onion skinning toggle for right-click or shift-click
            if is_right_click or is_shift_click:
                self.toggle_onion_skinning(strip_animation, frame_idx)
                LOG.debug(
                    'FilmStripWidget: Toggled onion skinning for %s[%s]',
                    strip_animation,
                    frame_idx,
                )
                return None  # Don't change frame selection for onion skinning toggle

            LOG.debug(
                'FilmStripWidget: Frame clicked, calling set_current_frame(%s, %s)',
                strip_animation,
                frame_idx,
            )
            self.set_current_frame(strip_animation, frame_idx)
            return (strip_animation, frame_idx)

        # Check if clicking on an animation label
        clicked_animation = self.widget.layout.get_animation_at_position(pos)
        if (
            clicked_animation
            and self.widget.animated_sprite
            and clicked_animation in self.widget.animated_sprite.animations
        ):
            # Enter edit mode for animation renaming
            self.widget.editing_animation = clicked_animation
            self.widget.editing_text = ''  # Start with blank buffer
            self.widget.original_animation_name = clicked_animation
            # Initialize cursor blink state
            self.widget.cursor_blink_time = clock.frame_clock_milliseconds()
            self.widget.cursor_visible = True
            LOG.debug(
                "FilmStripWidget: Entered edit mode for animation '%s'",
                clicked_animation,
            )
            self.widget.mark_dirty()  # Force redraw to show edit state
            # Don't change frame selection when entering edit mode
            return None

        # Check if clicking on preview area
        preview_click = self.handle_preview_click(pos)
        if preview_click:
            return preview_click

        # Check if clicking on the parent strip itself (outside of frames, labels, and preview).
        # pos is strip-local, so it is tested against the strip's own size, not its screen rect
        # (BUGS.md #168)
        if pygame.Rect((0, 0), self.widget.rect.size).collidepoint(pos):
            # Click is within the film strip widget but not on any specific element
            # This means the user clicked on the parent strip itself
            strip_animation = (
                next(iter(self.widget.animated_sprite.animations.keys()))
                if self.widget.animated_sprite and self.widget.animated_sprite.animations
                else ''
            )
            # Use the scene's global selected_frame to maintain consistency
            global_selected_frame = 0
            if hasattr(self.widget, 'parent_scene') and self.widget.parent_scene:
                global_selected_frame = getattr(self.widget.parent_scene, 'selected_frame', 0)
            LOG.debug(
                'FilmStripWidget: Parent strip clicked, selecting '
                'strip and calling set_current_frame'
                '(%s, %s)',
                strip_animation,
                global_selected_frame,
            )
            self.set_current_frame(strip_animation, global_selected_frame)
            return (strip_animation, global_selected_frame)

        LOG.debug('FilmStripWidget: No frame or animation clicked')
        return None

    def handle_hover(self, pos: tuple[int, int]) -> None:
        """Handle mouse hover over the film strip."""
        self.widget.hovered_frame = self.widget.layout.get_frame_at_position(pos)
        self.widget.hovered_animation = self.widget.layout.get_animation_at_position(pos)

        # Check for removal button hover
        self.widget.hovered_removal_button = self.widget.layout.get_removal_button_at_position(pos)

        # Handle tab hover effects
        self.handle_tab_hover(pos)

    def handle_preview_click(self, pos: tuple[int, int]) -> tuple[str, int] | None:
        """Handle mouse click on the preview area (right side).

        Returns (animation, frame_idx) if click was handled.

        Returns:
            tuple[str, int] | None: The result.

        """
        # Check if click is on the animated preview frame (right side)
        for anim_name, preview_rect in self.widget.preview_rects.items():
            if preview_rect.collidepoint(pos):
                # Cycle background color for all frames in this animation
                self.widget.background_color_index = (self.widget.background_color_index + 1) % len(
                    self.widget.BACKGROUND_COLORS
                )
                self.widget.background_color = self.widget.BACKGROUND_COLORS[
                    self.widget.background_color_index
                ]
                LOG.debug(
                    'Film strip background color changed to %s',
                    self.widget.background_color,
                )
                # When clicking on preview area, use the scene's global selected_frame
                # instead of the strip's own selected_frame
                global_selected_frame = 0
                if hasattr(self.widget, 'parent_scene') and self.widget.parent_scene:
                    global_selected_frame = getattr(self.widget.parent_scene, 'selected_frame', 0)
                return (anim_name, global_selected_frame)
        return None

    def handle_keyboard_input(self, event: KeyEvent) -> bool:
        """Handle keyboard input for animation renaming.

        Args:
            event: Keyboard event with 'key' and optionally 'unicode' attributes

        Returns:
            True if the event was handled, False otherwise

        """
        # Only handle keyboard input if we're in edit mode
        if not self.widget.editing_animation:
            return False

        # Handle Enter key to commit rename
        if hasattr(event, 'key') and event.key == pygame.K_RETURN:
            if self.widget.editing_text and self.widget.original_animation_name:
                new_name = self.widget.editing_text.strip()
                LOG.debug(
                    "FilmStripWidget: Attempting to rename '%s' to '%s'",
                    self.widget.original_animation_name,
                    new_name,
                )
                if new_name and new_name != self.widget.original_animation_name:
                    # Notify parent scene to handle the rename
                    if hasattr(self.widget, 'parent_scene') and self.widget.parent_scene:
                        LOG.debug(
                            'FilmStripWidget: Calling parent_scene.on_animation_rename',
                        )
                        self.widget.parent_scene.on_animation_rename(
                            self.widget.original_animation_name,
                            new_name,
                        )
                    else:
                        LOG.warning(
                            'FilmStripWidget: No parent_scene found! Cannot rename animation.',
                        )
                else:
                    LOG.debug(
                        'FilmStripWidget: Name unchanged or empty, not renaming',
                    )
            else:
                LOG.debug(
                    "FilmStripWidget: editing_text='%s', original_animation_name='%s'",
                    self.widget.editing_text,
                    self.widget.original_animation_name,
                )

            # Clear edit mode
            self.widget.editing_animation = None
            self.widget.editing_text = ''
            self.widget.original_animation_name = None
            self.widget.mark_dirty()
            LOG.debug('FilmStripWidget: Committed animation rename')
            return True

        # Handle Escape key to cancel editing
        if hasattr(event, 'key') and event.key == pygame.K_ESCAPE:
            # Clear edit mode without committing
            self.widget.editing_animation = None
            self.widget.editing_text = ''
            self.widget.original_animation_name = None
            self.widget.mark_dirty()
            LOG.debug('FilmStripWidget: Cancelled animation rename')
            return True

        # Handle backspace
        if hasattr(event, 'key') and event.key == pygame.K_BACKSPACE and self.widget.editing_text:
            self.widget.editing_text = self.widget.editing_text[:-1]
            # Reset cursor blink to show cursor after typing
            self.widget.cursor_blink_time = clock.frame_clock_milliseconds()
            self.widget.cursor_visible = True
            self.widget.mark_dirty()
            return True

        # Handle printable characters
        # Limit length to prevent overflow
        if (
            hasattr(event, 'unicode')
            and event.unicode
            and event.unicode.isprintable()
            and len(self.widget.editing_text) < ANIMATION_NAME_MAX_LENGTH
        ):
            self.widget.editing_text += event.unicode
            # Reset cursor blink to show cursor after typing
            self.widget.cursor_blink_time = clock.frame_clock_milliseconds()
            self.widget.cursor_visible = True
            self.widget.mark_dirty()
            return True

        return False

    def is_keyboard_selected(self, animation_name: str, frame_index: int) -> bool:
        """Check if a frame is selected via keyboard navigation.

        Args:
            animation_name: The animation name to check.
            frame_index: The frame index to check.

        Returns:
            True if the frame is keyboard-selected.

        """
        if not (hasattr(self.widget, 'parent_scene') and self.widget.parent_scene):
            return False
        parent = self.widget.parent_scene
        return (
            hasattr(parent, 'selected_animation')
            and hasattr(parent, 'selected_frame')
            and parent.selected_animation == animation_name
            and parent.selected_frame == frame_index
        )

    def get_controller_selection_color(
        self,
        animation_name: str,
        frame_index: int,
    ) -> tuple[int, int, int] | None:
        """Get the controller color if a controller has this frame selected.

        Returns:
            The controller color tuple, or None if not selected.

        """
        if not (
            hasattr(self.widget, 'parent_scene')
            and self.widget.parent_scene
            and hasattr(self.widget.parent_scene, 'controller_selections')
        ):
            return None

        for (
            controller_id,
            controller_selection,
        ) in self.widget.parent_scene.controller_selections.items():
            if not controller_selection.is_active():
                continue
            controller_animation, controller_frame = controller_selection.get_selection()
            if controller_animation != animation_name or controller_frame != frame_index:
                continue
            # Get controller color from multi-controller manager singleton
            from .controllers.manager import MultiControllerManager

            manager = MultiControllerManager.get_instance()
            for info in manager.controllers.values():
                if info.controller_id == controller_id:
                    return info.color
        return None

    def toggle_onion_skinning(self, animation_name: str, frame_index: int) -> None:
        """Toggle onion skinning for a specific frame."""
        # A click on a frame's onion skinning toggle must never crash the editor
        try:
            self._toggle_onion_skinning_and_redraw(animation_name, frame_index)
        except Exception:
            LOG.exception('Failed to toggle onion skinning')

    def _toggle_onion_skinning_and_redraw(self, animation_name: str, frame_index: int) -> None:
        """Toggle a frame's onion skinning, then redraw the film strip and the canvas."""
        from .onion_skinning import get_onion_skinning_manager

        onion_manager = get_onion_skinning_manager()
        new_state = onion_manager.toggle_frame_onion_skinning(animation_name, frame_index)

        LOG.debug(
            'Onion skinning toggled for %s[%s]: %s',
            animation_name,
            frame_index,
            new_state,
        )

        # Mark the film strip as dirty to trigger a redraw
        self.widget.force_redraw = True

        # Force canvas redraw to show onion skinning changes
        if (
            hasattr(self.widget, 'parent_scene')
            and self.widget.parent_scene
            and hasattr(self.widget.parent_scene, 'canvas')
            and self.widget.parent_scene.canvas
        ):
            self.widget.parent_scene.canvas.request_redraw()
            LOG.debug('Forced canvas redraw for onion skinning toggle')

    def set_frame_index(self, frame_index: int) -> None:
        """Set the current frame and update the canvas."""
        if not self.widget.animated_sprite:
            return

        # Update the current frame
        self.widget.current_frame = frame_index

        # Update scroll to keep the selected frame visible and centered
        self.widget.layout.update_scroll_for_frame(frame_index)

        # Update the parent canvas to show this frame
        if self.widget.parent_canvas and hasattr(self.widget.parent_canvas, 'canvas_interface'):
            self.widget.parent_canvas.canvas_interface.set_current_frame(
                self.widget.current_animation,
                frame_index,
            )

    def _find_clicked_frame(self, local_x: int, local_y: int) -> tuple[str, int] | None:
        """Find which frame was clicked at the given coordinates.

        Returns (animation, frame) if a frame was clicked, None otherwise.

        Returns:
            tuple[str, int] | None: The result.

        """
        for (anim_name, frame_idx), frame_rect in self.widget.frame_layouts.items():
            if frame_rect.collidepoint(local_x, local_y):
                return (anim_name, frame_idx)
        return None

    def handle_frame_click(self, pos: tuple[int, int]) -> tuple[str, int] | None:
        """Handle mouse click on the film strip.

        Returns (animation, frame) if a frame was clicked.

        Returns:
            tuple[str, int] | None: The result.

        """
        if not self.widget.animated_sprite:
            return None

        # Coordinates are already local to the film strip widget
        local_x, local_y = pos

        # Check if click is within film strip bounds
        if not (0 <= local_x < self.widget.rect.width and 0 <= local_y < self.widget.rect.height):
            return None

        return self._find_clicked_frame(local_x, local_y)

    def handle_tab_click(self, pos: tuple[int, int]) -> bool:
        """Handle mouse click on film tabs.

        Args:
            pos: Mouse position (x, y)

        Returns:
            True if a tab was clicked, False otherwise

        """
        from bitmappy.film_strip import FilmStripDeleteTab, FilmStripTab

        for tab in self.widget.film_tabs:
            if not tab.handle_click(pos):
                continue
            # Check if this is a FilmStripTab (horizontal bottom tab)
            if isinstance(tab, FilmStripTab):
                self.handle_add_animation_tab_click()
                tab.reset_click_state()
                return True
            if isinstance(tab, FilmStripDeleteTab):
                self.handle_delete_animation_tab_click()
                tab.reset_click_state()
                return True
            # Regular frame tab - create a new frame at the specified position
            self.insert_frame_at_tab(tab)
            tab.reset_click_state()
            return True
        return False

    def handle_add_animation_tab_click(self) -> None:
        """Handle click on the add-animation tab (horizontal bottom tab)."""
        if not (hasattr(self.widget, 'parent_scene') and self.widget.parent_scene):
            return
        current_animation = self.widget.current_animation
        if not (hasattr(self.widget.parent_scene, 'canvas') and self.widget.parent_scene.canvas):
            self.widget.parent_scene.film_strip_coordinator._add_new_animation()
            return
        animations = list(self.widget.parent_scene.canvas.animated_sprite.animations.keys())
        try:
            current_index = animations.index(current_animation)
            self.widget.parent_scene.film_strip_coordinator._add_new_animation(
                insert_after_index=current_index,
            )
        except ValueError:
            # Fallback to end if current animation not found
            self.widget.parent_scene.film_strip_coordinator._add_new_animation()

    def handle_delete_animation_tab_click(self) -> None:
        """Handle click on the delete-animation tab."""
        if not (hasattr(self.widget, 'parent_scene') and self.widget.parent_scene):
            return
        current_animation = self.widget.current_animation
        if not (hasattr(self.widget.parent_scene, 'canvas') and self.widget.parent_scene.canvas):
            return
        animations = list(self.widget.parent_scene.canvas.animated_sprite.animations.keys())
        if len(animations) > 1:
            self.widget.parent_scene.film_strip_coordinator._delete_animation(current_animation)

    def handle_tab_hover(self, pos: tuple[int, int]) -> bool:
        """Handle mouse hover over film tabs.

        Args:
            pos: Mouse position (x, y)

        Returns:
            True if hovering over a tab, False otherwise

        """
        hovered_any = False
        for tab in self.widget.film_tabs:
            if tab.handle_hover(pos):
                hovered_any = True
        return hovered_any

    def reset_all_tab_states(self) -> None:
        """Reset click and hover states for all tabs."""
        for tab in self.widget.film_tabs:
            tab.reset_click_state()
            tab.is_hovered = False

    def insert_frame_at_tab(self, tab: FilmTabWidget) -> None:
        """Insert a new frame at the position specified by the tab, and select it.

        One undo step: selecting the new frame is part of adding it, not a step of its own.

        Args:
            tab: The film tab that was clicked

        """
        parent_scene = getattr(self.widget, 'parent_scene', None)
        if not parent_scene:
            return  # Cannot create frame without parent scene canvas dimensions
        with parent_scene.selection_not_recorded():
            self._insert_and_select_frame_at_tab(tab)

    def insert_frame_as_one_undo_step(self, new_frame: SpriteFrame, insert_index: int) -> None:
        """Insert a made frame into the strip's animation and select it, as one undo step.

        What a picture dropped on the strip does with the frame made from it; a click on a frame
        tab does the same with a blank frame (``insert_frame_at_tab``).

        Args:
            new_frame: The frame to insert.
            insert_index: Where it goes in the strip's animation.

        """
        parent_scene = required(self.widget.parent_scene, what="the film strip's editor")
        with parent_scene.selection_not_recorded():
            self._insert_and_select_frame(new_frame, insert_index)

    def _insert_and_select_frame_at_tab(self, tab: FilmTabWidget) -> None:
        """Insert a new frame and select it (``insert_frame_at_tab`` makes it one undo step).

        Args:
            tab: The film tab that was clicked

        """
        if not self.widget.animated_sprite:
            return

        current_animation = self.widget.current_animation
        if current_animation not in self.widget.animated_sprite.animations:
            return

        # Create a new blank frame using the canonical helper from parent scene
        if not (
            hasattr(self.widget, 'parent_scene')
            and self.widget.parent_scene
            and hasattr(self.widget.parent_scene, 'canvas')
        ):
            return  # Cannot create frame without parent scene canvas dimensions

        frame_width = self.widget.parent_scene.canvas.pixels_across
        frame_height = self.widget.parent_scene.canvas.pixels_tall

        # Use the shared helper to create a blank frame with proper SRCALPHA support
        new_frame = self.widget.parent_scene.film_strip_coordinator._create_blank_frame(
            frame_width, frame_height, duration=0.5
        )

        # Determine insertion index
        if tab.insertion_type == 'before':
            insert_index = tab.target_frame_index
        else:  # "after"
            insert_index = tab.target_frame_index + 1

        self._insert_and_select_frame(new_frame, insert_index)

    def _insert_and_select_frame(self, new_frame: SpriteFrame, insert_index: int) -> None:
        """Insert a frame into the strip's animation, record the add and select the frame.

        Called inside ``selection_not_recorded``, so the add is the action's one undo step.

        Args:
            new_frame: The frame to insert.
            insert_index: Where it goes in the strip's animation.

        """
        animated_sprite = required(
            self.widget.animated_sprite, what="the film strip's animated sprite"
        )
        current_animation = self.widget.current_animation
        parent_scene = required(self.widget.parent_scene, what="the film strip's editor")

        # Insert the frame into the animated sprite
        animated_sprite.add_frame(current_animation, new_frame, insert_index)

        # Record the add: the action's one undo step
        frame_data: dict[str, Any] = {
            'width': new_frame.image.get_width(),
            'height': new_frame.image.get_height(),
            'pixels': new_frame.pixels.copy(),
            'duration': new_frame.duration,
            # The frame itself: an undo and redo take out and put back this frame, so its own
            # history (paints on it) stays with it
            'frame': new_frame,
        }
        parent_scene.film_strip_operation_tracker.add_frame_added(
            insert_index,
            current_animation,
            frame_data,
        )

        # CRITICAL: Reinitialize preview animations after adding a frame
        # This ensures the film strip picks up the new frame count and starts animating
        # if it was previously a single-frame animation
        self.widget.animation.initialize_preview_animations()

        # Tell the editor's film strip coordinator about the insertion. The editor scene has no
        # on_frame_inserted of its own, so asking the scene never reached it and the editor's
        # selected frame was never updated (BUGS.md #119)
        parent_scene.film_strip_coordinator.on_frame_inserted(current_animation, insert_index)

        # Select the newly created frame so the user can immediately start editing it
        LOG.debug(
            "FilmStripWidget: Selecting newly created frame %s in animation '%s'",
            insert_index,
            current_animation,
        )
        self.set_current_frame(current_animation, insert_index)

        # Also update the canvas to show the new frame
        parent_scene.canvas.show_frame(current_animation, insert_index)
        LOG.debug(
            'FilmStripWidget: Updated canvas to show new frame %s',
            insert_index,
        )

        # Recalculate layouts to include the new frame
        self.widget.layout.update_layout()

        # Recreate tabs for the new frame layout
        self.widget.layout.create_film_tabs()

        # Mark as dirty to trigger redraw
        self.widget.mark_dirty()

        # Reset debug timer for new frame dump (both are set in FilmStripWidget.__init__)
        self.widget.debug_start_time = 0.0
        self.widget.debug_last_dump_time = 0.0

    def handle_removal_button_click(self, pos: tuple[int, int]) -> bool:
        """Handle clicks on removal buttons.

        Args:
            pos: Click position (x, y)

        Returns:
            True if a removal button was clicked, False otherwise

        """
        LOG.debug('FilmStripWidget: Checking removal button click at %s', pos)

        if (
            not hasattr(self.widget, 'removal_button_layouts')
            or not self.widget.removal_button_layouts
        ):
            LOG.debug('FilmStripWidget: No removal button layouts found')
            return False

        LOG.debug(
            'FilmStripWidget: Checking %s removal buttons',
            len(self.widget.removal_button_layouts),
        )

        for (anim_name, frame_idx), button_rect in self.widget.removal_button_layouts.items():
            LOG.debug(
                'FilmStripWidget: Checking button %s[%s] at %s',
                anim_name,
                frame_idx,
                button_rect,
            )
            if button_rect.collidepoint(pos):
                LOG.debug(
                    'FilmStripWidget: Click hit removal button for %s[%s]',
                    anim_name,
                    frame_idx,
                )
                # CRITICAL: Add bounds checking to prevent invalid frame removal
                if (
                    self.widget.animated_sprite
                    and anim_name in self.widget.animated_sprite.animations
                    and frame_idx < len(self.widget.animated_sprite.animations[anim_name])
                ):
                    LOG.debug(
                        'FilmStripWidget: Removal button clicked for %s[%s]',
                        anim_name,
                        frame_idx,
                    )
                    # Show confirmation dialog instead of directly removing. The dialog
                    # belongs to the scene's film strip coordinator, not the scene (BUGS.md #90)
                    if hasattr(self.widget, 'parent_scene') and self.widget.parent_scene:
                        self.widget.parent_scene.film_strip_coordinator._show_delete_frame_confirmation(
                            anim_name, frame_idx
                        )
                    return True
                LOG.debug(
                    'FilmStripWidget: Cannot remove frame - index %s out of range',
                    frame_idx,
                )
                return False
        LOG.debug('FilmStripWidget: No removal button was clicked')
        return False

    def stop_animation_before_deletion(self, animation_name: str, frame_index: int) -> None:
        """Stop animation and adjust frame index before frame deletion."""
        if not (
            self.widget.animated_sprite
            and hasattr(self.widget.animated_sprite, 'frame_manager')
            and self.widget.animated_sprite.frame_manager.current_animation == animation_name
        ):
            return
        # Stop the animation to prevent it from accessing frames during deletion
        self.widget.animated_sprite.stop()

        # Adjust the current frame index before deletion
        if self.widget.animated_sprite.frame_manager.current_frame >= frame_index:
            self.widget.animated_sprite.frame_manager.current_frame = max(
                0,
                self.widget.animated_sprite.frame_manager.current_frame - 1,
            )

        LOG.debug(
            'FilmStripWidget: Stopped animation and adjusted frame index to %s',
            self.widget.animated_sprite.frame_manager.current_frame,
        )

    def track_frame_deletion_for_undo(
        self,
        frames: list[SpriteFrame],
        animation_name: str,
        frame_index: int,
    ) -> None:
        """Capture frame data and track deletion for undo/redo."""
        if not (
            hasattr(self.widget, 'parent_scene')
            and self.widget.parent_scene
            and hasattr(self.widget.parent_scene, 'film_strip_operation_tracker')
        ):
            return
        frame_to_remove = frames[frame_index]
        frame_data: dict[str, Any] = {
            'width': frame_to_remove.image.get_width(),
            'height': frame_to_remove.image.get_height(),
            # The frame's pixels, read from its surface if it has no pixel list
            'pixels': frame_to_remove.get_pixel_data(),
            'duration': frame_to_remove.duration,
            # Restored by FrameAddCommand; None when the frame uses the hitbox fallback
            'hitbox': (
                tuple(frame_to_remove.hitbox) if frame_to_remove.has_explicit_hitbox else None
            ),
            # The frame itself: undoing the delete puts this frame back, with its own history
            'frame': frame_to_remove,
        }
        self.widget.parent_scene.film_strip_operation_tracker.add_frame_deleted(
            frame_index,
            animation_name,
            frame_data,
        )

    def adjust_current_frame_after_deletion(self, animation_name: str, frame_index: int) -> None:
        """Adjust the widget's current frame after a frame deletion."""
        if not (
            hasattr(self.widget, 'current_animation')
            and self.widget.current_animation == animation_name
            and hasattr(self.widget, 'current_frame')
            and self.widget.current_frame >= frame_index
        ):
            return
        if self.widget.current_frame > 0:
            self.widget.current_frame -= 1
            LOG.debug(
                'FilmStripWidget: Selected previous frame %s after deletion',
                self.widget.current_frame,
            )
        else:
            self.widget.current_frame = 0
            LOG.debug(
                'FilmStripWidget: Stayed at frame 0 after deleting frame 0',
            )

    def clamp_animated_sprite_frame(self, animation_name: str, frames: list[SpriteFrame]) -> None:
        """Ensure the animated sprite's current frame is within bounds after deletion."""
        if not (
            self.widget.animated_sprite
            and hasattr(self.widget.animated_sprite, 'frame_manager')
            and self.widget.animated_sprite.frame_manager.current_animation == animation_name
        ):
            return
        remaining_frames = len(frames)
        if (
            remaining_frames > 0
            and self.widget.animated_sprite.frame_manager.current_frame >= remaining_frames
        ):
            self.widget.animated_sprite.frame_manager.current_frame = max(0, remaining_frames - 1)

        LOG.debug(
            'FilmStripWidget: After removal - animated sprite current_frame: %s, frames count: %s',
            self.widget.animated_sprite.frame_manager.current_frame,
            len(frames),
        )
        self.widget.animated_sprite.dirty = 1

    def remove_frame(self, animation_name: str, frame_index: int) -> None:
        """Remove a frame from the animated sprite, and select the frame that takes its place.

        One undo step: the selection is part of the delete, not a step of its own.

        Args:
            animation_name: Name of the animation
            frame_index: Index of the frame to remove

        """
        parent_scene = getattr(self.widget, 'parent_scene', None)
        if not parent_scene:
            self._remove_frame_and_select(animation_name, frame_index)
            return
        with parent_scene.selection_not_recorded():
            self._remove_frame_and_select(animation_name, frame_index)

    def _remove_frame_and_select(self, animation_name: str, frame_index: int) -> None:
        """Remove a frame and select another (``remove_frame`` makes it one undo step).

        Args:
            animation_name: Name of the animation
            frame_index: Index of the frame to remove

        """
        if (
            not self.widget.animated_sprite
            or animation_name not in self.widget.animated_sprite.animations
        ):
            LOG.debug(
                "FilmStripWidget: Cannot remove frame - animation '%s' not found",
                animation_name,
            )
            return

        frames = self.widget.animated_sprite.animations[animation_name]
        if frame_index < 0 or frame_index >= len(frames):
            LOG.debug(
                'FilmStripWidget: Cannot remove frame - index %s out of range',
                frame_index,
            )
            return

        # Don't allow removing the last frame of an animation
        if len(frames) <= 1:
            LOG.debug(
                "FilmStripWidget: Cannot remove the last frame of animation '%s'",
                animation_name,
            )
            return

        LOG.debug(
            "FilmStripWidget: Removing frame %s from animation '%s'",
            frame_index,
            animation_name,
        )

        # CRITICAL: Stop animation and reset frame index before deletion
        # to prevent race conditions
        self.stop_animation_before_deletion(animation_name, frame_index)

        # Capture frame data for undo/redo before removing
        self.track_frame_deletion_for_undo(frames, animation_name, frame_index)

        # Remove the frame
        frames.pop(frame_index)

        # Adjust current frame if necessary and select the previous frame
        self.adjust_current_frame_after_deletion(animation_name, frame_index)

        # Ensure the current frame is within bounds after deletion
        self.clamp_animated_sprite_frame(animation_name, frames)

        # Tell the editor's film strip coordinator about the removal, so it adjusts the
        # editor's selected frame (asking the scene never reached it: BUGS.md #119)
        coordinator = getattr(self.widget.parent_scene, 'film_strip_coordinator', None)
        if coordinator is not None:
            coordinator.on_frame_removed(animation_name, frame_index)

        # CRITICAL: Reinitialize preview animations after frame removal
        # This ensures the preview animation system is updated with the new frame count
        self.widget.animation.initialize_preview_animations()

        # CRITICAL: Adjust scroll offset to ensure 4 frames are visible after removal
        # Calculate the maximum scroll offset based on remaining frames
        remaining_frames = len(frames)
        if remaining_frames > self.widget.FRAMES_PER_VIEW:
            # Calculate frame spacing for scroll offset adjustment
            max_scroll = max(0, remaining_frames - self.widget.FRAMES_PER_VIEW)
            # Ensure scroll offset doesn't exceed the maximum
            self.widget.scroll_offset = min(self.widget.scroll_offset, max_scroll)
        else:
            # If FRAMES_PER_VIEW or fewer frames remain, reset scroll to show all frames
            self.widget.scroll_offset = 0

        # Recalculate layouts after frame removal
        self.widget.layout.update_layout()

        # Recreate tabs for the new frame layout
        self.widget.layout.create_film_tabs()

        # Mark as dirty to trigger redraw
        self.widget.mark_dirty()

        LOG.debug(
            "FilmStripWidget: Frame removed. Animation '%s' now has %s frames",
            animation_name,
            len(frames),
        )
