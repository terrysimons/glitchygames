"""Film strip coordination for the Bitmappy editor.

Manages film strip lifecycle, animation operations, frame management,
selection/navigation, and display synchronization. Extracted from
BitmapEditorScene to reduce class complexity.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import pygame

from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.render_target import display_surface
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame

from .constants import (
    LOG,
)
from .film_strip import FilmStripWidget
from .film_strip_sprite import FilmStripSprite
from .onion_skinning import get_onion_skinning_manager
from .scroll_arrow import ScrollArrowSprite

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .protocols import EditorContext


# Module-level, so its handler is added once: added in __init__, each instance added another
# to the one shared logger, never removed (3,545 over Bitmappy's tests, 2026-11-23)
FILM_STRIP_COORDINATOR_LOG = logging.getLogger('game.tools.bitmappy.film_strip_coordinator')
FILM_STRIP_COORDINATOR_LOG.addHandler(logging.NullHandler())

# The film strip slots: the first is level with the canvas, each next one this far below the last
# (a slot's height less the strips' overlap)
FILM_STRIP_SLOT_PITCH = 145 - 19


class FilmStripCoordinator:  # ruff: ignore[too-many-public-methods]
    """Coordinates film strip operations for the Bitmappy editor.

    Manages film strip lifecycle, animation add/delete/rename,
    frame operations, selection/navigation, scrolling, and display
    synchronization. Operates on editor state via the EditorContext protocol.
    """

    def __init__(self, editor: EditorContext) -> None:
        """Initialize the FilmStripCoordinator.

        Args:
            editor: The editor context providing access to shared state.

        """
        self.editor = editor
        self.log = FILM_STRIP_COORDINATOR_LOG

        # Internal state
        self._preserved_controller_selections: dict[int, Any] | None = None
        self.selected_strip: FilmStripWidget | None = None

    def create_blank_frame(self, width: int, height: int, duration: float = 0.5) -> SpriteFrame:
        """Create a blank frame, every pixel transparent, with proper alpha support.

        This is the canonical method for creating blank frames to ensure consistency
        across the codebase and proper per-pixel alpha support.

        Args:
            width: Width of the frame in pixels
            height: Height of the frame in pixels
            duration: Frame duration in seconds (default: 0.5)

        Returns:
            A new SpriteFrame, every pixel transparent (the key), with SRCALPHA support

        """
        from glitchygames.sprites.animated import SpriteFrame

        # Create surface with SRCALPHA to support per-pixel alpha transparency
        surface = pygame.Surface((width, height), pygame.SRCALPHA)
        surface.fill(TRANSPARENCY_KEY_COLOR)  # Transparent, like the frame's pixels

        # Create the SpriteFrame
        frame = SpriteFrame(surface, duration=duration)

        # Every pixel transparent: the key, magenta at alpha 0
        frame.pixels = [TRANSPARENCY_KEY_COLOR] * (width * height)

        return frame

    def _create_film_strips(self, groups: pygame.sprite.LayeredDirty | None) -> None:  # type: ignore[type-arg]
        """Create film strips for the current animated sprite - handles all loading scenarios."""
        self._log_film_strip_debug_state()

        animated_sprite = self.editor.canvas.animated_sprite
        LOG.debug(f'DEBUG: _create_film_strips proceeding with animated_sprite: {animated_sprite}')

        self._ensure_default_animation_exists(animated_sprite)

        film_strip_x, film_strip_width = self._calculate_film_strip_dimensions()
        film_strip_y_start = self.editor.canvas.rect.y  # Start at same vertical position as canvas

        # Calculate vertical spacing between strips
        strip_spacing = -19
        # Height of each film strip (increased by 20 pixels to
        # accommodate delete button and proper spacing)
        strip_height = 180

        # Create a separate film strip for each animation
        LOG.debug('DEBUG: Starting film strip creation loop')
        for strip_index, anim_name in enumerate(animated_sprite.animation_data):
            self._create_single_film_strip(  # type: ignore[arg-type]
                strip_index=strip_index,
                anim_name=anim_name,
                film_strip_x=film_strip_x,
                film_strip_y_start=int(film_strip_y_start),
                film_strip_width=film_strip_width,
                strip_height=strip_height,
                strip_spacing=strip_spacing,
                groups=groups,
            )

        # Create scroll arrows
        self._create_scroll_arrows()

        # Update visibility — this shows only 2 strips and calls mark_dirty()
        # on the visible ones, so they'll be rendered on the next update cycle.
        # No need to force_redraw() all strips here.
        self.update_film_strip_visibility()

        # Select the first film strip and set its frame 0 as active: no undo step, as a load
        # selects (there is nothing to go back to)
        LOG.debug('DEBUG: About to call _select_initial_film_strip')
        with self.editor.selection_not_recorded():
            self._select_initial_film_strip()

        # OLD SYSTEM REMOVED - Using new multi-controller system instead

        LOG.debug('DEBUG: _create_film_strips completed successfully')

        # Reinitialize multi-controller system for existing controllers AFTER film strips are fully
        # set up
        # Pass preserved controller selections if available
        preserved_selections = self._preserved_controller_selections
        self.editor.controller_handler.reinitialize_multi_controller_system(preserved_selections)

    def _create_single_film_strip(  # ruff: ignore[too-many-arguments]
        self,
        *,
        strip_index: int,
        anim_name: str,
        film_strip_x: int,
        film_strip_y_start: int,
        film_strip_width: int,
        strip_height: int,
        strip_spacing: int,
        groups: pygame.sprite.LayeredDirty | None,  # type: ignore[type-arg]
    ) -> None:
        """Create a single film strip widget and sprite for one animation.

        Args:
            strip_index: Index of this strip in the animation list
            anim_name: Name of the animation, already in the canvas sprite: the strip shows the
                sprite's own frame list for it, read here and never handed in, so a second list
                cannot exist
                (bugs/2026-12-16-a-new-animations-added-frames-were-only-in-its-film-strip.md)
            film_strip_x: X position for the film strip
            film_strip_y_start: Starting Y position for film strips
            film_strip_width: Width of each film strip
            strip_height: Height of each film strip
            strip_spacing: Vertical spacing between strips
            groups: Sprite groups to add the film strip sprite to

        """
        frames = self.editor.canvas.animated_sprite.animation_data[anim_name]
        LOG.debug(
            f'DEBUG: Creating film strip {strip_index} for animation {anim_name} with'
            f' {len(frames)} frames',
        )
        LOG.debug(
            'Creating film strip %s for animation %s with %s frames',
            strip_index,
            anim_name,
            len(frames),
        )
        # Create a single animated sprite with just this animation
        # Use the proper constructor to ensure all attributes are initialized
        single_anim_sprite = AnimatedSprite()
        single_anim_sprite.animation_data = {anim_name: frames}

        # Properly initialize the frame manager state
        single_anim_sprite.frame_manager.current_animation = anim_name
        single_anim_sprite.frame_manager.current_frame = 0

        # Set up the sprite to be ready for animation
        single_anim_sprite.set_animation(anim_name)
        single_anim_sprite.is_looping = True
        single_anim_sprite.play()

        # DEBUG: Log the sprite state
        LOG.debug(f'Created single_anim_sprite for {anim_name}:')
        LOG.debug(f'  _animations: {list(single_anim_sprite.animation_data.keys())}')
        LOG.debug(f'  animation_order: {single_anim_sprite.animation_order}')
        LOG.debug(f'  current_animation: {single_anim_sprite.current_animation}')
        LOG.debug(f'  is_playing: {single_anim_sprite.is_playing}')
        LOG.debug(f'  is_looping: {single_anim_sprite.is_looping}')

        # Calculate Y position with scrolling
        base_y = film_strip_y_start + (strip_index * (strip_height + strip_spacing))
        scroll_y = base_y - (self.editor.film_strip_scroll_offset * (strip_height + strip_spacing))

        # Create film strip widget for this animation
        film_strip = FilmStripWidget(
            x=film_strip_x,
            y=scroll_y,
            width=film_strip_width,
            height=strip_height,
        )
        film_strip.set_animated_sprite(single_anim_sprite)
        film_strip.strip_index = strip_index  # type: ignore[attr-defined] # ty: ignore[missing-attribute]  # Track which strip this is

        # The scene first: the layout builds the strip's tabs, and its delete-animation tab
        # exists only when the scene's sprite has another animation to keep
        film_strip.parent_scene = self.editor

        # Update the layout to calculate frame positions
        LOG.debug(f'Updating layout for film strip {strip_index} ({anim_name})')
        film_strip.update_layout()
        LOG.debug(
            f'Film strip {strip_index} layout updated, frame_layouts has'
            f' {len(film_strip.frame_layouts)} entries',
        )

        # Store the strip in the film strips dictionary
        self.editor.film_strips[anim_name] = film_strip

        # Create film strip sprite for rendering
        film_strip_sprite = FilmStripSprite(
            film_strip_widget=film_strip,
            x=film_strip_x,
            y=scroll_y,
            width=film_strip_width,
            height=film_strip.rect.height,
            groups=groups,
        )

        # Debug: Check if film strip sprite was added to groups
        self.log.debug(
            'Created film strip sprite for %s, groups: %s',
            anim_name,
            film_strip_sprite.groups(),
        )
        LOG.debug(
            f'DEBUG: Film strip sprite {anim_name} added to {len(film_strip_sprite.groups())}'
            f' groups: {film_strip_sprite.groups()}',
        )

        # Connect the film strip to the canvas
        film_strip_sprite.set_parent_canvas(self.editor.canvas)
        film_strip.set_parent_canvas(self.editor.canvas)

        # Set parent scene reference for the film strip sprite
        film_strip_sprite.parent_scene = self.editor

        # Set up bidirectional reference between film strip widget and sprite
        film_strip.film_strip_sprite = film_strip_sprite
        film_strip_sprite.film_strip_widget = film_strip

        # Store the film strip sprite
        self.editor.film_strip_sprites[anim_name] = film_strip_sprite

        # CRITICAL: Mark film strip sprite as dirty and force initial redraw
        # This ensures the film strip updates properly on first load
        film_strip_sprite.dirty = 1
        film_strip.mark_dirty()
        film_strip_sprite.force_redraw()

    def _log_film_strip_debug_state(self) -> None:
        """Log the canvas sprite and its animations, for film strip creation diagnostics."""
        animated_sprite = self.editor.canvas.animated_sprite
        LOG.debug(f'DEBUG: self.editor.canvas.animated_sprite: {animated_sprite}')
        LOG.debug(
            'DEBUG: self.editor.canvas.animated_sprite._animations:'
            f' {animated_sprite.animation_data}',
        )

    def _ensure_default_animation_exists(self, animated_sprite: AnimatedSprite) -> None:
        """Ensure there's always at least one animation with one frame for film strip creation."""
        if animated_sprite.animation_data:
            return

        LOG.debug('DEBUG: No animations found, creating default animation with one frame')
        from glitchygames.sprites.animated import SpriteFrame

        frame_width = self.editor.canvas.pixels_across
        frame_height = self.editor.canvas.pixels_tall
        frame_surface = pygame.Surface((frame_width, frame_height), pygame.SRCALPHA)
        frame_surface.fill(TRANSPARENCY_KEY_COLOR)  # Transparent, like the frame's pixels

        default_frame = SpriteFrame(frame_surface)
        default_frame.set_pixel_data([TRANSPARENCY_KEY_COLOR] * (frame_width * frame_height))

        animated_sprite.animation_data = {'default': [default_frame]}
        # Nobody chose it: until a rename, one frame of it is saved as a still picture
        animated_sprite.unchosen_animation_name = 'default'
        animated_sprite.frame_manager.current_animation = 'default'
        animated_sprite.frame_manager.current_frame = 0

    def _calculate_film_strip_dimensions(self) -> tuple[int, int]:
        """Calculate the x position and width for film strips.

        The width runs to the right edge of the scene's own screen (``display_surface()``).

        Returns:
            Tuple of (film_strip_x, film_strip_width).

        Raises:
            RuntimeError: There is no screen yet (no display and no render target).

        """
        # Film strip left x = color well right x + 1 (the sliders' setup made the color well)
        film_strip_x = self.editor.color_well.rect.right + 1

        # The scene's own screen: the window, or a render target when Bitmappy runs inside another
        # game (an Arcade tile), where pygame.display.get_surface() is the host's window
        screen = display_surface()
        if screen is None:
            message = 'Bitmappy has no screen: display_surface() is None (no display, no target)'
            raise RuntimeError(message)
        screen_width = screen.get_width()
        available_width = screen_width - film_strip_x
        film_strip_width = max(300, available_width)

        return int(film_strip_x), int(film_strip_width)

    def _select_initial_film_strip(self) -> None:
        """Select the first film strip and set its frame 0 as active on initialization."""
        if not self.editor.film_strips:
            return

        animation_names = self.animation_names_in_order()

        if animation_names:
            first_animation = animation_names[0]

            # Select this animation and frame 0
            self.editor.canvas.show_frame(first_animation, 0)

            # Update global selection state
            self.editor.selected_animation = first_animation
            self.editor.selected_frame = 0

            # Mark all film strips as dirty so they redraw with correct selection state
            for strip_widget in self.editor.film_strips.values():
                strip_widget.mark_dirty()

    def update_film_strip_visibility(self) -> None:
        """Update which film strips are visible based on scroll offset."""
        if not self.editor.film_strips:
            return

        animation_names = self.animation_names_in_order()

        # Show only the visible range of strips
        start_index = self.editor.film_strip_scroll_offset
        end_index = min(start_index + self.editor.max_visible_strips, len(animation_names))

        # Hide all strips first
        for anim_name in self.editor.film_strips:
            if anim_name in self.editor.film_strip_sprites:
                self.editor.film_strip_sprites[anim_name].visible = False

        # Show only the visible strips and position them in fixed slots
        for i in range(start_index, end_index):
            anim_name = animation_names[i]
            if anim_name in self.editor.film_strips and anim_name in self.editor.film_strip_sprites:
                film_strip = self.editor.film_strips[anim_name]
                film_strip_sprite = self.editor.film_strip_sprites[anim_name]

                # Position in its fixed slot
                fixed_y = self._film_strip_slot_top(i - start_index)

                # Update positions
                film_strip.rect.y = fixed_y
                film_strip_sprite.rect.y = fixed_y
                film_strip_sprite.visible = True

                # Mark as dirty to ensure redraw after repositioning
                film_strip.mark_dirty()

        # Update scroll arrows
        self.update_scroll_arrows()

    def _film_strip_slot_top(self, slot_index: int) -> int:
        """The screen y of a film strip slot's top: the slots stay put as the view scrolls.

        Returns:
            int: The slot's top.

        """
        return int(self.editor.canvas.rect.y) + slot_index * FILM_STRIP_SLOT_PITCH

    def film_strip_slot_rects(self) -> list[pygame.Rect]:
        """The rects of the film strip slots in use, top slot first.

        As many slots as strips can be shown at once (up to ``max_visible_strips``). A slot's
        place depends on neither the scroll nor which animation is in it, so layout read from
        here stays put while the strips scroll
        (bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md).

        Returns:
            list[pygame.Rect]: The slots' rects (none without film strips).

        """
        if not self.editor.film_strips:
            return []
        film_strip_x, film_strip_width = self._calculate_film_strip_dimensions()
        strip_height = max(int(strip.rect.height) for strip in self.editor.film_strips.values())
        slots_in_use = min(self.editor.max_visible_strips, len(self.editor.film_strips))
        return [
            pygame.Rect(
                film_strip_x, self._film_strip_slot_top(slot_index), film_strip_width, strip_height
            )
            for slot_index in range(slots_in_use)
        ]

    def _create_scroll_arrows(self) -> None:
        """Create scroll arrow sprites, taking the one a previous load made out of the scene."""
        # A load rebuilds the arrow: the old one is killed, or it stays in the group (and, if the
        # strip list was scrolled, stays drawn at the top)
        if self.editor.scroll_up_arrow is not None:
            self.editor.scroll_up_arrow.kill()
        # Film strip left x = color well right x + 1; strips start level with the canvas
        film_strip_x = self.editor.color_well.rect.right + 1
        film_strip_y_start = self.editor.canvas.rect.y

        # Create up arrow (above first strip)
        up_arrow_y = film_strip_y_start - 30
        self.editor.scroll_up_arrow = ScrollArrowSprite(
            x=int(film_strip_x) + 10,
            y=int(up_arrow_y),
            width=20,
            height=20,
            groups=self.editor.all_sprites,
            direction='up',
        )

    def update_scroll_arrows(self) -> None:
        """Update scroll arrow visibility based on scroll state."""
        # Show up arrow if we can scroll up (None until _create_scroll_arrows makes it)
        if self.editor.scroll_up_arrow is not None:
            should_show = self.editor.film_strip_scroll_offset > 0
            if self.editor.scroll_up_arrow.visible != should_show:
                self.editor.scroll_up_arrow.visible = should_show
                self.editor.scroll_up_arrow.dirty = 1

    @staticmethod
    def _unused_animation_name(*, animation_names: Iterable[str]) -> str:
        """Return the first ``strip_<number>`` name, from the animation count + 1 up, not in use.

        Starting at the count + 1 keeps the familiar ``strip_2``, ``strip_3``, ... when nothing
        was deleted or renamed; after a delete (or with a loaded sprite's own names) that name can
        still be in use, so the number goes up until the name is free.

        Args:
            animation_names: The names of the sprite's animations.

        Returns:
            str: A name no animation uses.

        """
        names_in_use = set(animation_names)
        strip_number = len(names_in_use) + 1
        while f'strip_{strip_number}' in names_in_use:
            strip_number += 1
        return f'strip_{strip_number}'

    def add_new_animation(self, insert_after_index: int | None = None) -> None:
        """Add a new animation (film strip), select its first frame and scroll to it.

        One undo step: selecting the new animation is part of adding it, not a step of its own.

        Args:
            insert_after_index: Index to insert the new strip after (None for end)

        """
        with self.editor.selection_not_recorded():
            self._add_and_select_new_animation(insert_after_index)

    def _add_and_select_new_animation(self, insert_after_index: int | None) -> None:
        """Add a new animation and select it (``add_new_animation`` makes it one undo step).

        Args:
            insert_after_index: Index to insert the new strip after (None for end)

        """
        # Create a new animation (film strip) under a name no animation uses yet: storing it
        # under a name in use would silently replace that animation's frames (BUGS.md #169)
        new_animation_name = self._unused_animation_name(
            animation_names=self.editor.canvas.animated_sprite.animation_data.keys(),
        )

        # Create a blank frame for the new animation using the canonical helper
        # Get the canvas pixel dimensions (same as original canvas)
        pixels_across = self.editor.canvas.pixels_across
        pixels_tall = self.editor.canvas.pixels_tall

        # Use the shared helper to create a blank frame with proper SRCALPHA support
        animated_frame = self.create_blank_frame(pixels_across, pixels_tall, duration=1.0)

        # Insert the new animation at the specified position
        if insert_after_index is not None:
            # Get current animations as a list to maintain order
            current_animations = list(self.editor.canvas.animated_sprite.animation_data.items())

            # Create new ordered dict with the new animation inserted
            new_animations = {}
            for i, (anim_name, frames) in enumerate(current_animations):
                new_animations[anim_name] = frames
                if i == insert_after_index:
                    # Insert the new animation after this one
                    new_animations[new_animation_name] = [animated_frame]

            # If we didn't insert yet (insert_after_index >= len), add at end
            if insert_after_index >= len(current_animations):
                new_animations[new_animation_name] = [animated_frame]

            # Replace the animations dict
            self.editor.canvas.animated_sprite.animation_data = new_animations
        else:
            # Add at the end (original behavior)
            self.editor.canvas.animated_sprite.animation_data[new_animation_name] = [
                animated_frame,
            ]

        # Track animation creation for undo/redo
        animation_data = {
            'frames': [
                {
                    'width': animated_frame.image.get_width(),
                    'height': animated_frame.image.get_height(),
                    'pixels': animated_frame.pixels.copy(),
                    'duration': animated_frame.duration,
                },
            ],
            'frame_count': 1,
            # Where it went, so a redo puts it back there, as a delete's undo does
            # (bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md)
            'position': list(self.editor.canvas.animated_sprite.animation_data).index(
                new_animation_name
            ),
        }
        self.editor.film_strip_operation_tracker.add_animation_added(
            new_animation_name,
            animation_data,
        )

        # Add just the new strip incrementally instead of rebuilding all strips
        self._add_single_film_strip(new_animation_name)

        # Select, scroll to, and activate the new animation
        self._activate_new_animation(new_animation_name)

    def animation_names_in_order(self) -> list[str]:
        """The animations in the canvas sprite's order: the one order source for the film strips.

        The strip dicts (`film_strips`, `film_strip_sprites`) are looked up by name only; their
        insertion order means nothing. Every reader of the animations' order reads the sprite's:
        the strips shown, controller navigation and scrolling and the panels' strip rects through
        this helper; the insert and delete (their positions, recorded for undo) and the strip
        tabs' index by reading `animation_data` directly, the same dict. So an action that adds
        or renames a strip key cannot move a strip
        (bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md).

        Returns:
            list[str]: The animation names, in the sprite's (and the saved file's) order.

        """
        return list(self.editor.canvas.animated_sprite.animation_data)

    def _add_single_film_strip(self, anim_name: str) -> None:
        """Add a single film strip incrementally without rebuilding all existing strips.

        The strip reads the sprite's own frame list for the animation (see
        ``_create_single_film_strip``): a copy took frames added through the strip out of the
        sprite, the saved file and the undo history.

        Args:
            anim_name: Name of the new animation, already in the canvas sprite.

        """
        film_strip_x, film_strip_width = self._calculate_film_strip_dimensions()
        film_strip_y_start = self.editor.canvas.rect.y
        strip_height = 180
        strip_spacing = -19
        strip_index = len(self.editor.film_strips)

        self._create_single_film_strip(  # pyright: ignore[reportUnknownMemberType]
            strip_index=strip_index,
            anim_name=anim_name,
            film_strip_x=film_strip_x,
            film_strip_y_start=int(film_strip_y_start),
            film_strip_width=film_strip_width,
            strip_height=strip_height,
            strip_spacing=strip_spacing,
            groups=self.editor.all_sprites,
        )

        # A strip's tabs depend on how many animations there are (the delete tab shows from the
        # second on): every strip builds them again, not only the new one
        for film_strip in self.editor.film_strips.values():
            film_strip.layout.create_film_tabs()

        self.update_film_strip_visibility()
        # A second strip puts a second slot in use: the AI panel moves up below that slot
        self.editor.update_ai_sprite_position()

    def _activate_new_animation(self, new_animation_name: str) -> None:
        """Select, scroll to, and activate a newly created animation.

        Args:
            new_animation_name: Name of the newly created animation to activate

        """
        # Select the 0th frame of the new animation so the user can immediately start editing it
        LOG.debug(
            'BitmapEditorScene: Selecting frame 0 of newly created animation'
            f" '{new_animation_name}'",
        )
        # Not an undo step of its own (add_new_animation pauses recording)
        self.editor.canvas.show_frame(new_animation_name, 0)

        # Update the undo/redo manager with the current frame for frame-specific operations
        self.editor.undo_redo_manager.set_current_frame(new_animation_name, 0)
        LOG.debug(
            'BitmapEditorScene: Updated undo/redo manager to track frame 0 of'
            f" '{new_animation_name}'",
        )

        # Scroll the new animation (now the canvas's current one) into view, where it is in the
        # order: an insert puts it between others, not last
        # (bugs/2026-12-08-an-inserted-animation-was-selected-but-scrolled-out-of-view.md)
        self.scroll_to_current_animation()

        # Select the new frame and notify the canvas
        self.editor.selected_animation = new_animation_name
        self.editor.selected_frame = 0

        # Notify the canvas to switch to the new frame
        self._notify_canvas_of_new_animation(new_animation_name)

    def _notify_canvas_of_new_animation(self, new_animation_name: str) -> None:
        """Switch the canvas to display the new animation and force a redraw.

        Args:
            new_animation_name: Name of the animation to switch to

        """
        LOG.debug(f"DEBUG: Switching to new animation '{new_animation_name}', frame 0")
        LOG.debug(
            'DEBUG: Animated sprite current animation:'
            f' {self.editor.canvas.animated_sprite.current_animation}',
        )
        current_frame = self.editor.canvas.animated_sprite.current_frame
        LOG.debug(f'DEBUG: Animated sprite current frame: {current_frame}')
        self.editor.canvas.show_frame(new_animation_name, 0)
        current_anim = self.editor.canvas.animated_sprite.current_animation
        current_frame = self.editor.canvas.animated_sprite.current_frame
        LOG.debug(f'DEBUG: After switch - current animation: {current_anim}')
        LOG.debug(f'DEBUG: After switch - current frame: {current_frame}')
        LOG.debug(
            f'DEBUG: New frame surface size: {self.editor.canvas.animated_sprite.image.get_size()}',
        )

        # Force the animated sprite to update its surface
        self.editor.canvas.animated_sprite._update_surface_and_mark_dirty()  # type: ignore[reportPrivateUsage]

        # Force the canvas to redraw with the new frame
        self.editor.canvas.request_redraw()

    def delete_animation(self, animation_name: str, *, confirmed: bool = False) -> None:
        """Delete an animation (film strip), and select a frame of one that remains.

        One undo step: the selection is part of the delete, not a step of its own.

        Args:
            animation_name: The name of the animation to delete
            confirmed: If True, skip confirmation dialog and delete immediately

        """
        with self.editor.selection_not_recorded():
            self._delete_animation_and_select(animation_name, confirmed=confirmed)

    def _delete_animation_and_select(self, animation_name: str, *, confirmed: bool) -> None:
        """Delete an animation and select another (``delete_animation`` makes it one step).

        Args:
            animation_name: The name of the animation to delete
            confirmed: If True, skip confirmation dialog and delete immediately

        """
        # Check if we have more than one animation
        animations = list(self.editor.canvas.animated_sprite.animation_data.keys())
        if len(animations) <= 1:
            self.log.warning('Cannot delete the last remaining animation')
            return

        # Show confirmation dialog unless already confirmed
        if not confirmed:
            self._show_delete_animation_confirmation(animation_name)
            return

        # Remove the animation from the sprite
        if animation_name not in self.editor.canvas.animated_sprite.animation_data:
            return

        # Get the position of the deleted animation before deletion
        all_animations = list(self.editor.canvas.animated_sprite.animation_data.keys())
        deleted_index = all_animations.index(animation_name)

        # Capture animation data for undo/redo before deletion
        self._capture_animation_deletion_for_undo(animation_name)

        del self.editor.canvas.animated_sprite.animation_data[animation_name]
        # Transitions from or to the deleted animation are dropped (each logged); the undo
        # command captured them and the animation's settings to restore them
        self.editor.canvas.animated_sprite.remove_transitions_for_animation(animation_name)
        self.editor.canvas.animated_sprite.forget_animation_settings(animation_name)
        self.log.info('Deleted animation: %s at index %s', animation_name, deleted_index)

        # Switch to the first remaining animation and select the previous frame (one always
        # remains: the last animation is never deleted, see the check above)
        # The selection is part of the delete (delete_animation): one undo step brings the
        # animation back
        remaining_animations = list(self.editor.canvas.animated_sprite.animation_data.keys())
        self._select_animation_after_deletion(remaining_animations, animation_name)

    def _capture_animation_deletion_for_undo(self, animation_name: str) -> None:
        """Capture animation data for undo/redo before deletion.

        Args:
            animation_name: Name of the animation being deleted

        """
        # Get the animation data before deletion
        animated_sprite = self.editor.canvas.animated_sprite
        animation = animated_sprite.animation_data[animation_name]
        animation_data: dict[str, Any] = {
            'frames': [],
            'frame_count': len(animation),
            # Restored by AnimationDeleteCommand.undo: the animation's place in the order, its
            # loop flag and frame interval, and the transitions the delete drops
            'position': list(animated_sprite.animation_data).index(animation_name),
            'loop_flag': animated_sprite._loop_flags.get(animation_name),  # type: ignore[reportPrivateUsage]
            'frame_interval': animated_sprite._animation_frame_intervals.get(animation_name),  # type: ignore[reportPrivateUsage]
            'transitions': animated_sprite.transitions_for_animation(animation_name),
            # Taken out of the onion skinning manager, which keeps them by name: the delete's
            # undo gives them back (AnimationAddCommand), and no animation that later takes the
            # name shows them
            'onion_marks': get_onion_skinning_manager().take_animation_marks(animation_name),
        }

        # Capture frame data for each frame in the animation
        for frame in animation:
            frame_data = {
                'width': frame.image.get_width(),
                'height': frame.image.get_height(),
                # The frame's pixels, read from its surface if it has no pixel list
                'pixels': frame.get_pixel_data(),
                'duration': frame.duration,
                # The frame itself: undoing the delete puts this frame back, with its own history
                'frame': frame,
            }
            animation_data['frames'].append(frame_data)

        # Track animation deletion for undo/redo
        self.editor.film_strip_operation_tracker.add_animation_deleted(
            animation_name,
            animation_data,
        )

    def _select_animation_after_deletion(
        self,
        remaining_animations: list[str],
        deleted_animation_name: str,
    ) -> None:
        """Select a frame in the first remaining animation after a deletion.

        Args:
            remaining_animations: List of remaining animation names
            deleted_animation_name: Name of the animation that was deleted

        """
        new_animation = remaining_animations[0]

        # Try to select the previous frame in the remaining animation
        # If the deleted animation had frames, try to select a frame at a similar position
        if self.editor.selected_frame > 0:
            # Select the previous frame if available
            target_frame = max(0, self.editor.selected_frame - 1)
        else:
            # If no previous frame, select the last frame of the remaining animation
            target_frame = max(
                0,
                len(self.editor.canvas.animated_sprite.animation_data[new_animation]) - 1,
            )

        # Ensure the target frame is within bounds
        max_frame = len(self.editor.canvas.animated_sprite.animation_data[new_animation]) - 1
        target_frame = min(target_frame, max_frame)

        # Recreate film strips to reflect the deletion first: on_sprite_loaded resets the
        # canvas and the selection to frame 0 of the first animation, so the frame computed
        # above is shown after it, not before (BUGS.md #99: it was always lost)
        self.log.debug(
            'Recreating film strips after animation deletion. Remaining animations: %s',
            remaining_animations,
        )
        self.on_sprite_loaded(self.editor.canvas.animated_sprite)

        self.editor.canvas.show_frame(new_animation, target_frame)

        # Update selection state
        self.editor.selected_animation = new_animation
        self.editor.selected_frame = target_frame

        # on_sprite_loaded clamped the scroll offset to the remaining strips (BUGS.md #170):
        # scroll the selected strip into view
        self.scroll_to_current_animation()
        self.update_film_strip_visibility()
        self.update_scroll_arrows()

        self.log.info(
            "Selected frame %s in animation '%s' after deleting '%s'",
            target_frame,
            new_animation,
            deleted_animation_name,
        )

    def _show_delete_animation_confirmation(self, animation_name: str) -> None:
        """Show confirmation dialog before deleting an animation.

        Args:
            animation_name: Name of the animation to potentially delete

        """
        self.log.info('Showing delete confirmation dialog for animation: %s', animation_name)

        from glitchygames.ui.dialogs import DeleteAnimationDialogScene

        # Create confirmation callback that deletes the animation
        def on_confirm() -> None:
            self.log.info('User confirmed deletion of animation: %s', animation_name)
            self.delete_animation(animation_name, confirmed=True)

        # Create cancel callback that resets tab states
        def on_cancel() -> None:
            self.log.info('User cancelled deletion of animation: %s', animation_name)
            # Reset all film strip tab states to unhighlight the delete button
            for film_strip_sprite in self.editor.film_strip_sprites.values():
                if film_strip_sprite.film_strip_widget is not None:
                    film_strip_sprite.film_strip_widget.reset_all_tab_states()
                    film_strip_sprite.dirty = 1  # Force redraw

        # Create the confirmation dialog scene
        confirmation_scene = DeleteAnimationDialogScene(
            previous_scene=self.editor,  # type: ignore[reportArgumentType] # ty: ignore[invalid-argument-type]
            animation_name=animation_name,
            on_confirm_callback=on_confirm,
            on_cancel_callback=on_cancel,
        )

        # Set the dialog's background to the screenshot
        confirmation_scene.background = self.editor.screenshot

        # Switch to the confirmation dialog at the end of the frame, as the editor's other
        # dialogs do. The coordinator has no game_engine (BUGS.md #90: switching through it
        # raised AttributeError, so no unconfirmed delete ever opened its dialog)
        self.editor.next_scene = confirmation_scene

    def show_delete_frame_confirmation(self, animation_name: str, frame_index: int) -> None:
        """Show confirmation dialog before deleting a frame.

        Args:
            animation_name: Name of the animation containing the frame
            frame_index: Index of the frame to potentially delete

        """
        self.log.info(
            'Showing delete frame confirmation dialog for %s[%s]',
            animation_name,
            frame_index,
        )

        from glitchygames.ui.dialogs import DeleteFrameDialogScene

        # Create confirmation callback that deletes the frame
        def on_confirm() -> None:
            self.log.info(
                'User confirmed deletion of frame %s from animation: %s',
                frame_index,
                animation_name,
            )
            # Find the film strip widget for this animation and call its _remove_frame method
            if animation_name in self.editor.film_strip_sprites:
                film_strip_sprite = self.editor.film_strip_sprites[animation_name]
                if film_strip_sprite.film_strip_widget is not None:
                    film_strip_sprite.film_strip_widget._remove_frame(animation_name, frame_index)  # type: ignore[reportPrivateUsage]

        # Create cancel callback that resets removal button highlight
        def on_cancel() -> None:
            self.log.info(
                'User cancelled deletion of frame %s from animation: %s',
                frame_index,
                animation_name,
            )
            # Reset the removal button highlight by clearing hover state
            if animation_name in self.editor.film_strip_sprites:
                film_strip_sprite = self.editor.film_strip_sprites[animation_name]
                if film_strip_sprite.film_strip_widget is not None:
                    film_strip_sprite.film_strip_widget.hovered_removal_button = None
                    film_strip_sprite.dirty = 1  # Force redraw

        # Create the confirmation dialog scene
        confirmation_scene = DeleteFrameDialogScene(
            previous_scene=self.editor,  # type: ignore[reportArgumentType] # ty: ignore[invalid-argument-type]
            animation_name=animation_name,
            frame_index=frame_index,
            on_confirm_callback=on_confirm,
            on_cancel_callback=on_cancel,
        )

        # Set the dialog's background to the screenshot
        confirmation_scene.background = self.editor.screenshot

        # Switch to the confirmation dialog at the end of the frame, as the editor's other
        # dialogs do. The coordinator has no game_engine (BUGS.md #90: switching through it
        # raised AttributeError, so no unconfirmed delete ever opened its dialog)
        self.editor.next_scene = confirmation_scene

    def is_mouse_in_film_strip_area(self, mouse_pos: tuple[int, int]) -> bool:
        """Check if mouse position is within the film strip area.

        Args:
            mouse_pos: (x, y) mouse position

        Returns:
            True if mouse is in film strip area, False otherwise

        """
        if not self.editor.film_strip_sprites:
            self.log.debug('No film strip sprites available for mouse pos %s', mouse_pos)
            return False

        # Check if mouse is within any shown film strip's bounds (a hidden strip keeps its last
        # rect, which may be where no strip is shown, or where another is)
        for anim_name, film_strip_sprite in self.editor.film_strip_sprites.items():
            if film_strip_sprite.visible and film_strip_sprite.rect.collidepoint(mouse_pos):
                self.log.debug(
                    "Mouse %s is in film strip '%s' at %s",
                    mouse_pos,
                    anim_name,
                    film_strip_sprite.rect,
                )
                return True

        self.log.debug('Mouse %s is not in any film strip area', mouse_pos)
        return False

    def handle_film_strip_drag_scroll(self, mouse_y: int) -> None:
        """Handle mouse drag scrolling for film strips.

        Args:
            mouse_y: Current mouse Y position

        """
        if not self.editor.is_dragging_film_strips or self.editor.film_strip_drag_start_y is None:
            self.log.debug('Not dragging film strips or no start Y')
            return

        # Calculate drag distance
        drag_distance = mouse_y - self.editor.film_strip_drag_start_y
        start_y = self.editor.film_strip_drag_start_y
        self.log.debug(
            'Drag distance: %s, start Y: %s, current Y: %s',
            drag_distance,
            start_y,
            mouse_y,
        )

        # Convert drag distance to scroll offset change.
        # Each film strip is ~100px tall, so scroll by 1 per 100 pixels.
        strip_height = 100
        scroll_change = int(drag_distance / strip_height)

        # Calculate new scroll offset
        if self.editor.film_strip_drag_start_offset is None:
            return
        new_offset = self.editor.film_strip_drag_start_offset + scroll_change

        # Clamp to valid range
        total_animations = len(self.editor.canvas.animated_sprite.animation_data)
        max_scroll = max(0, total_animations - self.editor.max_visible_strips)
        new_offset = max(0, min(new_offset, max_scroll))
        self.log.debug(
            'Scroll change: %s, new offset: %s, max scroll: %s',
            scroll_change,
            new_offset,
            max_scroll,
        )

        # Update scroll offset if it changed
        if new_offset != self.editor.film_strip_scroll_offset:
            old_offset = self.editor.film_strip_scroll_offset
            self.log.debug('Updating scroll offset from %s to %s', old_offset, new_offset)
            self.editor.film_strip_scroll_offset = new_offset
            self.update_film_strip_visibility()
            self.update_scroll_arrows()
        else:
            self.log.debug('No scroll offset change needed')

    def setup_film_strips(self) -> None:
        """Set up film strips for the current animated sprite."""
        # Initialize film strip storage
        self.editor.film_strips = {}
        self.editor.film_strip_sprites = {}

        # Create film strips for the canvas sprite's animations
        if self.editor.canvas.animated_sprite.animation_data:
            LOG.debug('DEBUG: About to call _create_film_strips (first call)')
            self._create_film_strips(self.editor.all_sprites)  # type: ignore[arg-type]
            LOG.debug('DEBUG: Finished calling _create_film_strips (first call)')

        # Set up parent scene reference for canvas
        self.editor.canvas.parent_scene = self.editor

    def on_file_opened(self, opened_sprite: AnimatedSprite) -> None:
        """Show an opened file's strips from the top, its first animation shown and selected.

        The owner's rule (bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md): a
        file opened never keeps the previous file's scroll. The rebuilds that are not a file
        opened (a delete, an undo or redo) go to on_sprite_loaded alone, which keeps the scroll
        as far as the strips fill the slots.

        Args:
            opened_sprite: The sprite the file holds.

        """
        self.editor.film_strip_scroll_offset = 0
        self.on_sprite_loaded(opened_sprite)

    def on_sprite_loaded(self, loaded_sprite: AnimatedSprite) -> None:
        """Handle when a new sprite is loaded - recreate film strips."""
        self.log.debug('=== _on_sprite_loaded called ===')
        LOG.debug(f'DEBUG: _on_sprite_loaded called with sprite: {loaded_sprite}')
        LOG.debug(f'DEBUG: Sprite animations: {list(loaded_sprite.animation_data.keys())}')

        # Preserve controller selections before clearing film strips
        preserved_controller_selections = {}
        for controller_id, controller_selection in self.editor.controller_selections.items():
            if controller_selection.is_active():
                animation, frame = controller_selection.get_selection()
                preserved_controller_selections[controller_id] = (animation, frame)

        # Store preserved selections for use in _create_film_strips
        self._preserved_controller_selections = preserved_controller_selections

        # Clear existing film strips
        self.log.debug('Clearing %s existing film strips', len(self.editor.film_strips))
        for film_strip_sprite in self.editor.film_strip_sprites.values():
            film_strip_sprite.kill()
        self.editor.film_strips.clear()
        self.editor.film_strip_sprites.clear()

        # Create new film strips for the loaded sprite
        if loaded_sprite.animation_data:
            self.log.debug(
                'Creating new film strips for loaded sprite with %s animations',
                len(loaded_sprite.animation_data),
            )
            LOG.debug(
                f'DEBUG: _on_sprite_loaded recreating {len(loaded_sprite.animation_data)}'
                ' film strips',
            )

            # Update the canvas to use the loaded sprite's animations
            self.editor.canvas.animated_sprite = loaded_sprite

            # CRITICAL FIX: Update the scene's animated_sprite reference to the loaded sprite
            # This ensures film strips use the correct sprite data
            self.editor.canvas.animated_sprite = loaded_sprite

            # Check if canvas needs resizing and resize if necessary
            self.editor.canvas._check_and_resize_canvas(loaded_sprite)  # type: ignore[reportPrivateUsage]

            # Set the canvas to show the first frame of the first animation
            first_animation = next(iter(loaded_sprite.animation_data.keys()))
            self.editor.canvas.current_animation = first_animation
            self.editor.canvas.current_frame = 0

            # Update the canvas interface to sync with the new sprite
            self.editor.canvas.canvas_interface.set_current_frame(first_animation, 0)

            # Force the canvas to redraw with the new sprite
            self.editor.canvas.request_redraw()

            # Note: The loaded sprite will be configured to play by the film strip widgets
            # The canvas should remain static for editing

            # The view keeps its scroll only as far as the loaded sprite's strips fill the slots
            # (a delete and an undo or redo rebuild through here, BUGS.md #170; a file opened
            # starts at the top, on_file_opened)
            last_full_offset = max(
                0, len(loaded_sprite.animation_data) - self.editor.max_visible_strips
            )
            self.editor.film_strip_scroll_offset = min(
                self.editor.film_strip_scroll_offset, last_full_offset
            )

            LOG.debug('DEBUG: About to call _create_film_strips (second call)')
            self._create_film_strips(self.editor.all_sprites)  # type: ignore[arg-type]
            LOG.debug('DEBUG: Finished calling _create_film_strips (second call)')
            self.log.debug('Film strips created for loaded sprite')

            # Initialize global selection to first frame of first animation
            first_animation = next(iter(loaded_sprite.animation_data.keys()))
            self.editor.selected_animation = first_animation
            self.editor.selected_frame = 0
            self.selected_strip = None  # Will be set when first frame is selected

            # The AI panel sits below the second slot in use: place it on the new strips' slots
            # (a canvas resized during the load placed it before they were built)
            self.editor.update_ai_sprite_position()
        else:
            self.log.debug('No animations found in loaded sprite')

    def on_film_strip_frame_selected(
        self,
        film_strip_widget: FilmStripWidget,
        animation: str,
        frame: int,
    ) -> None:
        """Handle frame selection in a film strip."""
        # Find the strip name by looking up the film_strip_widget in film_strips
        strip_name = 'unknown'
        for name, strip in self.editor.film_strips.items():
            if strip == film_strip_widget:
                strip_name = name
                break
        LOG.debug(
            f"BitmapEditorScene: Frame selected - {animation}[{frame}] in strip '{strip_name}'",
        )

        # Update canvas to show the selected frame
        LOG.debug(f'BitmapEditorScene: Updating canvas to show {animation}[{frame}]')
        self.editor.canvas.show_frame(animation, frame)

        # Store global selection state
        self.editor.selected_animation = animation
        self.editor.selected_frame = frame

        # Update keyboard selection in all film strips using SelectionManager
        # OLD SYSTEM REMOVED - Using new multi-controller system instead
        # OLD SYSTEM DISABLED - Using new multi-controller system instead
        # The old SelectionManager system has been replaced by the new multi-controller system
        # Update film strip selection state
        self.update_film_strip_selection_state()
        self.selected_strip = film_strip_widget

        # OLD SYSTEM REMOVED - Using new multi-controller system instead

    def select_frame_without_an_undo_step(self, animation: str, frame: int) -> bool:
        """Select a frame as part of an action or of an undo: no undo step of its own.

        The canvas, the editor's selection and the film strips all move to the frame, as a click
        on it does (``on_film_strip_frame_selected``), and the undo manager's current frame
        follows, so the next selection goes back to this one.

        Args:
            animation: The animation's name.
            frame: The frame's index.

        Returns:
            True if the frame exists and is selected, False if it does not exist.

        """
        frames = self.editor.canvas.animated_sprite.animation_data.get(animation)
        if frames is None or not 0 <= frame < len(frames):
            LOG.warning('Cannot select %s[%s]: no such frame', animation, frame)
            return False
        with self.editor.selection_not_recorded():
            self.on_film_strip_frame_selected(self.editor.film_strips[animation], animation, frame)
        return True

    def _rename_animation_in_sprite(
        self,
        sprite_to_update: AnimatedSprite,
        old_name: str,
        new_name: str,
    ) -> None:
        """Rename an animation within an animated sprite's internal data structures.

        Args:
            sprite_to_update: The animated sprite whose animation dict should be updated.
            old_name: The current animation name.
            new_name: The new animation name.

        """
        # Frames (in place in the animation order), loop flag, frame interval, transitions
        # and the current animation all follow the new name (BUGS.md #45)
        sprite_to_update.rename_animation(old_name=old_name, new_name=new_name)

    def _track_animation_rename_for_undo(self, *, old_name: str, new_name: str) -> None:
        """Record an animation rename so undo and redo can reverse and repeat it.

        Args:
            old_name: The animation's name before the rename.
            new_name: The animation's name after the rename.

        """
        self.editor.film_strip_operation_tracker.add_animation_renamed(
            old_name=old_name,
            new_name=new_name,
        )

    def _rename_film_strip_widget_internals(
        self,
        strip_widget: FilmStripWidget,
        old_name: str,
        new_name: str,
    ) -> None:
        """Update a FilmStripWidget's internal animated_sprite after animation rename.

        Args:
            strip_widget: The FilmStripWidget to update.
            old_name: The old animation name.
            new_name: The new animation name.

        """
        # CRITICAL: Update the FilmStripWidget's own animated_sprite
        if not (
            strip_widget.animated_sprite is not None
            and old_name in strip_widget.animated_sprite.animation_data
        ):
            return

        # The sprite's own rename keeps every other animation and the order's place, and moves
        # the current animation whatever the order: the hand-written rename set the order to
        # [new_name], dropping the strip's other animations (BUGS.md #178 item 21)
        strip_widget.animated_sprite.rename_animation(old_name=old_name, new_name=new_name)
        self.log.debug(
            "Updated FilmStripWidget's internal sprite: '%s' -> '%s'",
            old_name,
            new_name,
        )

    def _update_film_strip_layout_after_rename(
        self,
        strip_widget: FilmStripWidget,
        new_name: str,
    ) -> None:
        """Recalculate film strip layout and sprite dimensions after rename.

        Args:
            strip_widget: The FilmStripWidget to update.
            new_name: The new animation name.

        """
        # Recalculate layout to update animation_layouts with new name
        strip_widget.update_layout()
        # Update bounding box (rect) after layout recalculation
        strip_widget._update_height()  # type: ignore[reportPrivateUsage]
        self._resize_film_strip_sprite_to_widget(strip_widget, new_name)
        # Ensure redraw
        strip_widget.mark_dirty()

    def _resize_film_strip_sprite_to_widget(
        self,
        strip_widget: FilmStripWidget,
        animation_name: str,
    ) -> None:
        """Size an animation's film strip sprite, if it has one, to its widget's rect.

        Args:
            strip_widget: The FilmStripWidget whose rect gives the size.
            animation_name: The animation whose film strip sprite to resize.

        """
        if animation_name not in self.editor.film_strip_sprites:
            return
        film_strip_sprite = self.editor.film_strip_sprites[animation_name]
        film_strip_sprite.rect.height = strip_widget.rect.height
        film_strip_sprite.rect.width = strip_widget.rect.width
        # Update sprite surface size
        film_strip_sprite.image = pygame.Surface(
            (strip_widget.rect.width, strip_widget.rect.height),
            pygame.SRCALPHA,
        )
        film_strip_sprite.dirty = 1

    def _rename_in_film_strips_dict(self, old_name: str, new_name: str) -> None:
        """Rename an animation in the film_strips and film_strip_sprites dictionaries.

        Args:
            old_name: The old animation name.
            new_name: The new animation name.

        """
        if old_name not in self.editor.film_strips:
            return

        self.editor.film_strips[new_name] = self.editor.film_strips[old_name]
        del self.editor.film_strips[old_name]

        # Update the specific FilmStripWidget's internal state
        strip_widget = self.editor.film_strips[new_name]
        if strip_widget.current_animation == old_name:
            strip_widget.current_animation = new_name

        self._rename_film_strip_widget_internals(strip_widget, old_name, new_name)

        # Update film_strip_sprites dictionary (keyed by animation name)
        if old_name in self.editor.film_strip_sprites:
            self.editor.film_strip_sprites[new_name] = self.editor.film_strip_sprites[old_name]
            del self.editor.film_strip_sprites[old_name]
            self.log.debug("Updated film_strip_sprites dict: '%s' -> '%s'", old_name, new_name)

        self._update_film_strip_layout_after_rename(strip_widget, new_name)

    def _move_name_keyed_state(self, *, old_name: str, new_name: str) -> None:
        """Move everything the editor keeps under an animation's name to its new name.

        The one place for that: the rename, its undo and its redo all come through
        ``on_animation_rename``. State that follows the animation by name is moved here, as it is;
        state that is rebuilt from the sprite (the strips' layouts, the controllers' derived
        film strip selections) is not. The record of the bug that led here is
        bugs/2026-12-16-a-renamed-animation-left-its-name-keyed-state-behind.md
        (with the whole list).

        Args:
            old_name: The animation's name before the rename.
            new_name: The animation's name after it.

        """
        strip_widget = self.editor.film_strips.get(new_name)
        if strip_widget is not None:
            strip_widget.rename_animation_state(old_name=old_name, new_name=new_name)
        get_onion_skinning_manager().rename_animation(old_name=old_name, new_name=new_name)
        for controller_selection in self.editor.controller_selections.values():
            controller_selection.rename_animation(old_name=old_name, new_name=new_name)

    def _mark_all_film_strips_dirty(self) -> None:
        """Mark all film strips and their sprites as dirty for redraw."""
        for strip_name, strip_widget in self.editor.film_strips.items():
            strip_widget.mark_dirty()
            # Mark the film strip sprite as dirty=2 for full surface blit
            if strip_name in self.editor.film_strip_sprites:
                self.editor.film_strip_sprites[strip_name].dirty = 1

            # Mark the animated sprite as dirty to ensure animation updates
            if strip_widget.animated_sprite is not None:
                strip_widget.animated_sprite.dirty = 1

    def on_animation_rename(self, old_name: str, new_name: str) -> None:
        """Handle animation name changes from film strip editing.

        One undo step: the canvas moving to the renamed animation is part of the rename.
        """
        with self.editor.selection_not_recorded():
            self._rename_animation_and_follow_it(old_name, new_name)

    def _rename_animation_and_follow_it(self, old_name: str, new_name: str) -> None:
        """Rename an animation; the canvas and the selection follow it to its new name."""
        self.log.debug("BitmapEditorScene: Animation renamed from '%s' to '%s'", old_name, new_name)

        sprite_to_update = self.editor.canvas.animated_sprite

        # Update the animated sprite's animation names
        if old_name not in sprite_to_update.animation_data:
            self.log.warning(
                "BitmapEditorScene: Animation '%s' not found for renaming",
                old_name,
            )
        elif new_name in sprite_to_update.animation_data:
            # Renaming onto an existing animation would overwrite its frames
            self.log.warning(
                "BitmapEditorScene: Cannot rename '%s' to '%s': that animation exists",
                old_name,
                new_name,
            )
        else:
            self._rename_animation_in_sprite(sprite_to_update, old_name, new_name)
            self._track_animation_rename_for_undo(old_name=old_name, new_name=new_name)

            # Update current animation if it was the renamed one
            if self.editor.selected_animation == old_name:
                self.editor.selected_animation = new_name

            # The canvas shows the animation by name: follow it to its new name, or it keeps
            # showing a name no animation has
            canvas = self.editor.canvas
            if canvas.current_animation == old_name:
                canvas.show_frame(new_name, canvas.current_frame)

            self._rename_in_film_strips_dict(old_name, new_name)
            self._move_name_keyed_state(old_name=old_name, new_name=new_name)

            self.log.debug(
                "BitmapEditorScene: Successfully renamed animation '%s' to '%s'",
                old_name,
                new_name,
            )

        # Mark all film strips as dirty so they redraw with correct selection state
        self._mark_all_film_strips_dirty()

    def on_frame_inserted(self, animation: str, frame_index: int) -> None:
        """Handle when a new frame is inserted into an animation.

        Args:
            animation: The animation name where the frame was inserted
            frame_index: The index where the frame was inserted

        """
        LOG.debug(f'BitmapEditorScene: Frame inserted at {animation}[{frame_index}]')

        # Update canvas to show the new frame if it's the current animation
        if self.editor.selected_animation == animation:
            LOG.debug(
                f'BitmapEditorScene: Updating canvas to show new frame {animation}[{frame_index}]',
            )
            self.editor.canvas.show_frame(animation, frame_index)
            self.editor.selected_frame = frame_index

        # Update the selected_frame in the film strip widget for the current animation
        for strip_name, strip_widget in self.editor.film_strips.items():
            if strip_name == animation:
                # Update the selected_frame in the film strip widget
                strip_widget.selected_frame = frame_index
                LOG.debug(
                    f'BitmapEditorScene: Updated film strip {strip_name} selected_frame to'
                    f' {frame_index}',
                )

            strip_widget.mark_dirty()
            # Mark the film strip sprite as dirty=2 for full surface blit
            if strip_name in self.editor.film_strip_sprites:
                self.editor.film_strip_sprites[strip_name].dirty = 1

            # Mark the animated sprite as dirty to ensure animation updates
            if strip_widget.animated_sprite is not None:
                strip_widget.animated_sprite.dirty = 1

    def _adjust_selected_frame_after_removal(self, animation: str, _frame_index: int) -> None:
        """Adjust the selected frame index after a frame removal and update the canvas.

        Args:
            animation: The animation name where the frame was removed.
            _frame_index: The index of the removed frame (unused, kept for API compatibility).

        """
        # If we removed a frame before or at the current position, adjust the selected frame
        if self.editor.selected_frame > 0:
            self.editor.selected_frame -= 1
        else:
            # If we were at frame 0 and removed it, stay at frame 0 (which is now the next
            # frame)
            self.editor.selected_frame = 0

        # Ensure the selected frame is within bounds
        if animation in self.editor.canvas.animated_sprite.animation_data:
            max_frame = len(self.editor.canvas.animated_sprite.animation_data[animation]) - 1
            if self.editor.selected_frame > max_frame:
                self.editor.selected_frame = max(0, max_frame)

        # Update canvas to show the adjusted frame
        LOG.debug(
            'BitmapEditorScene: Updating canvas to show adjusted frame'
            f' {animation}[{self.editor.selected_frame}]',
        )
        try:
            self.editor.canvas.show_frame(animation, self.editor.selected_frame)
        except (IndexError, KeyError) as e:
            LOG.debug(f'BitmapEditorScene: Error updating canvas: {e}')
            # Fallback to frame 0 if there's an error
            self.editor.selected_frame = 0
            if (
                animation in self.editor.canvas.animated_sprite.animation_data
                and len(self.editor.canvas.animated_sprite.animation_data[animation]) > 0
            ):
                self.editor.canvas.show_frame(animation, 0)

    def on_frame_removed(self, animation: str, frame_index: int) -> None:
        """Handle when a frame is removed from an animation.

        Args:
            animation: The animation name where the frame was removed
            frame_index: The index where the frame was removed

        """
        LOG.debug(f'BitmapEditorScene: Frame removed at {animation}[{frame_index}]')

        # Adjust selected frame if necessary
        if (
            self.editor.selected_animation == animation
            and self.editor.selected_frame >= frame_index
        ):
            self._adjust_selected_frame_after_removal(animation, frame_index)

        # Update the selected_frame in the film strip widget for the current animation
        for strip_name, strip_widget in self.editor.film_strips.items():
            if strip_name == animation:
                strip_widget.selected_frame = self.editor.selected_frame
                LOG.debug(
                    f'BitmapEditorScene: Updated film strip {strip_name} selected_frame to'
                    f' {strip_widget.selected_frame}',
                )

            strip_widget.mark_dirty()
            # Mark the film strip sprite as dirty=2 for full surface blit
            if strip_name in self.editor.film_strip_sprites:
                self.editor.film_strip_sprites[strip_name].dirty = 1

            # Mark the animated sprite as dirty to ensure animation updates
            if strip_widget.animated_sprite is not None:
                strip_widget.animated_sprite.dirty = 1

    def update_film_strip_selection_state(self) -> None:
        """Update the selection state of all film strips based on current selection."""
        current_animation = self.editor.selected_animation
        current_frame = self.editor.selected_frame

        for strip_name, strip_widget in self.editor.film_strips.items():
            # Each film strip should have its current_animation set to its own animation name
            # for proper sprocket rendering
            strip_widget.current_animation = strip_name

            if strip_name == current_animation:
                # This is the selected strip - mark it as selected
                strip_widget.is_selected = True
                strip_widget.selected_frame = current_frame
                LOG.debug(
                    f'BitmapEditorScene: Marking strip {strip_name} as selected with frame'
                    f' {current_frame}',
                )
            else:
                # This is not the selected strip - deselect it but preserve its selected_frame
                strip_widget.is_selected = False
                # Don't reset selected_frame - each strip maintains its own selection
                LOG.debug(
                    f'BitmapEditorScene: Deselecting strip {strip_name} (preserving'
                    f' selected_frame={strip_widget.selected_frame})',
                )

            # Mark the strip as dirty to trigger full redraw
            strip_widget.mark_dirty()
            # Also mark the film strip sprite as dirty=2 for full surface blit
            if strip_name in self.editor.film_strip_sprites:
                self.editor.film_strip_sprites[strip_name].dirty = 1

            # Mark the animated sprite as dirty to ensure animation updates
            if strip_widget.animated_sprite is not None:
                strip_widget.animated_sprite.dirty = 1

    def switch_to_film_strip(self, animation_name: str, frame: int = 0) -> None:
        """Switch to a specific film strip and frame, deselecting the previous one."""
        LOG.debug(f'BitmapEditorScene: Switching to film strip {animation_name}[{frame}]')

        # Deselect the current strip if there is one
        if self.selected_strip is not None:
            LOG.debug('BitmapEditorScene: Deselecting current strip')
            # The strip keeps its own animation: only is_selected says it is not the one edited
            self.selected_strip.is_selected = False
            self.selected_strip.current_frame = 0
            self.selected_strip.mark_dirty()
            # Mark the film strip sprite as dirty=2 for full surface blit
            for strip_sprite in self.editor.film_strip_sprites.values():
                if strip_sprite.film_strip_widget == self.selected_strip:
                    strip_sprite.dirty = 1
                    break

            # Mark the animated sprite as dirty to ensure animation updates
            if self.selected_strip.animated_sprite is not None:
                self.selected_strip.animated_sprite.dirty = 1

        # Select the new strip
        if animation_name in self.editor.film_strips:
            new_strip = self.editor.film_strips[animation_name]
            new_strip.is_selected = True
            # Set current_animation to the strip's own animation name for sprocket rendering
            new_strip.current_animation = animation_name
            new_strip.current_frame = frame
            new_strip.mark_dirty()

            # Mark the new film strip sprite as dirty=2 for full surface blit
            if animation_name in self.editor.film_strip_sprites:
                self.editor.film_strip_sprites[animation_name].dirty = 1

            # Mark the animated sprite as dirty to ensure animation updates
            if new_strip.animated_sprite is not None:
                new_strip.animated_sprite.dirty = 1

            # Update global selection state
            self.editor.selected_animation = animation_name
            self.editor.selected_frame = frame
            self.selected_strip = new_strip

            # Update canvas to show the selected frame
            self.editor.canvas.show_frame(animation_name, frame)

            LOG.debug(f'BitmapEditorScene: Selected strip {animation_name} with frame {frame}')
        else:
            LOG.debug(f'BitmapEditorScene: Film strip {animation_name} not found')

    def scroll_to_current_animation(self) -> None:
        """Scroll the film strip view to show the selected animation.

        Shows the currently selected animation if it's not visible.
        """
        # Get the current animation name
        current_animation = self.editor.canvas.current_animation
        if not current_animation:
            return

        animation_names = self.animation_names_in_order()
        if current_animation not in animation_names:
            return

        # Find the index of the current animation
        current_index = animation_names.index(current_animation)

        # Calculate the scroll offset needed to show this animation
        # We want to show the current animation in the visible area
        if current_index < self.editor.film_strip_scroll_offset:
            # Current animation is above the visible area, scroll up
            self.editor.film_strip_scroll_offset = current_index
            self.log.debug(
                'Scrolling up to show animation %s at index %s',
                current_animation,
                current_index,
            )
        elif current_index >= self.editor.film_strip_scroll_offset + self.editor.max_visible_strips:
            # Current animation is below the visible area, scroll down
            self.editor.film_strip_scroll_offset = (
                current_index - self.editor.max_visible_strips + 1
            )
            self.log.debug(
                'Scrolling down to show animation %s at index %s',
                current_animation,
                current_index,
            )
        else:
            # Current animation is already visible, no scrolling needed
            self.log.debug(
                'Animation %s is already visible at index %s',
                current_animation,
                current_index,
            )
            return

        # Update visibility and scroll arrows
        self.update_film_strip_visibility()
        self.update_scroll_arrows()

        # Update the film strip selection to show the current frame
        self._update_film_strip_selection()

    def scroll_film_strips_up(self) -> None:
        """Scroll film strips up (show earlier animations)."""
        if self.editor.film_strip_scroll_offset > 0:
            self.editor.film_strip_scroll_offset -= 1
            self.update_film_strip_visibility()

    def _select_first_visible_film_strip(self) -> None:
        """Select the first visible film strip and set its frame 0 as active."""
        if not self.editor.film_strips:
            return

        animation_names = self.animation_names_in_order()

        # Find the first visible animation
        start_index = self.editor.film_strip_scroll_offset
        if start_index < len(animation_names):
            first_visible_animation = animation_names[start_index]

            # Select this animation and frame 0
            self.editor.canvas.show_frame(first_visible_animation, 0)

            # Update the film strip widget to show the correct frame selection
            if first_visible_animation in self.editor.film_strips:
                film_strip_widget = self.editor.film_strips[first_visible_animation]
                film_strip_widget.set_current_frame(first_visible_animation, 0)

            # Update global selection state
            self.editor.selected_animation = first_visible_animation
            self.editor.selected_frame = 0

            # Mark all film strips as dirty so they redraw with correct selection state
            for strip_widget in self.editor.film_strips.values():
                strip_widget.mark_dirty()

    def _navigate_frame(self, direction: int) -> None:
        """Navigate to the next or previous frame in the current animation.

        Args:
            direction: 1 for next frame, -1 for previous frame

        """
        current_animation = self.editor.canvas.current_animation
        if not current_animation:
            LOG.debug('BitmapEditorScene: No current animation selected for frame navigation')
            return

        # Get the current frame index
        current_frame = self.editor.selected_frame

        # Get all frames for the current animation
        if current_animation not in self.editor.canvas.animated_sprite.animation_data:
            LOG.debug(
                f"BitmapEditorScene: Animation '{current_animation}' not found in animated sprite",
            )
            return

        frames = self.editor.canvas.animated_sprite.animation_data[current_animation]
        total_frames = len(frames)

        if total_frames == 0:
            LOG.debug(f"BitmapEditorScene: Animation '{current_animation}' has no frames")
            return

        # Calculate new frame index with wrapping
        new_frame = (current_frame + direction) % total_frames

        LOG.debug(
            f'BitmapEditorScene: Navigating from frame {current_frame} to frame {new_frame} in'
            f" animation '{current_animation}' (total frames: {total_frames})",
        )

        # Update the canvas to show the new frame
        self.editor.canvas.show_frame(current_animation, new_frame)

        # Update the film strip widget to show the correct frame selection
        if current_animation in self.editor.film_strips:
            film_strip_widget = self.editor.film_strips[current_animation]
            film_strip_widget.set_current_frame(current_animation, new_frame)
            film_strip_widget.mark_dirty()

        # Update global selection state
        self.editor.selected_animation = current_animation
        self.editor.selected_frame = new_frame

        # Mark the film strip sprite as dirty for redraw
        if current_animation in self.editor.film_strip_sprites:
            self.editor.film_strip_sprites[current_animation].dirty = 1

    def scroll_film_strips_down(self) -> None:
        """Scroll film strips down (show later animations)."""
        total_animations = len(self.editor.canvas.animated_sprite.animation_data)
        max_scroll = max(0, total_animations - self.editor.max_visible_strips)

        # Check if there are more strips below that we can scroll to
        if self.editor.film_strip_scroll_offset < max_scroll:
            self.editor.film_strip_scroll_offset += 1
            self.update_film_strip_visibility()

    def _select_last_visible_film_strip(self) -> None:
        """Select the last visible film strip and set its frame 0 as active."""
        if not self.editor.film_strips:
            return

        animation_names = self.animation_names_in_order()

        # Find the last visible animation
        start_index = self.editor.film_strip_scroll_offset
        end_index = min(start_index + self.editor.max_visible_strips, len(animation_names))

        if end_index > start_index:
            last_visible_animation = animation_names[end_index - 1]

            # Select this animation and frame 0
            self.editor.canvas.show_frame(last_visible_animation, 0)

            # Update the film strip widget to show the correct frame selection
            if last_visible_animation in self.editor.film_strips:
                film_strip_widget = self.editor.film_strips[last_visible_animation]
                film_strip_widget.set_current_frame(last_visible_animation, 0)

            # Update global selection state
            self.editor.selected_animation = last_visible_animation
            self.editor.selected_frame = 0

            # Mark all film strips as dirty so they redraw with correct selection state
            for strip_widget in self.editor.film_strips.values():
                strip_widget.mark_dirty()

    def update_film_strips_for_frame(self, animation: str, frame: int) -> None:
        """Update film strips when frame changes."""
        self.log.debug(
            '_update_film_strips_for_frame called: animation=%s, frame=%s',
            animation,
            frame,
        )
        if self.editor.film_strips:
            strip_keys = list(self.editor.film_strips.keys())
            self.log.debug('Found %s film strips: %s', len(self.editor.film_strips), strip_keys)
            # Update the film strip for the current animation
            if animation in self.editor.film_strips:
                film_strip = self.editor.film_strips[animation]
                self.log.debug('Updating film strip for animation %s', animation)
                # Directly update the selection without triggering handlers to avoid infinite loops
                film_strip.current_animation = animation
                film_strip.current_frame = frame
                film_strip.update_scroll_for_frame(frame)
                film_strip.update_layout()
                film_strip.mark_dirty()
                self.log.debug(
                    'Film strip updated: current_animation=%s, current_frame=%s',
                    film_strip.current_animation,
                    film_strip.current_frame,
                )
            else:
                self.log.debug('Animation %s not found in film strips', animation)

            # Mark visible film strip sprites as dirty
            for film_strip_sprite in self.editor.film_strip_sprites.values():
                if film_strip_sprite.visible:
                    film_strip_sprite.dirty = 1

    def update_film_strips_for_pixel_update(self) -> None:
        """Update visible film strips when pixel data changes."""
        film_strip_sprites = self.editor.film_strip_sprites

        for strip_name, film_strip in self.editor.film_strips.items():
            strip_sprite = film_strip_sprites.get(strip_name)
            if strip_sprite and not strip_sprite.visible:
                continue
            film_strip.mark_dirty()

        # Film strip animated sprites should use original animation frames, not canvas content

    def update_film_strips_for_pasted_frame(self) -> None:
        """Update the film strips when a frame's pixels and duration are replaced.

        A paste, a dropped picture and their undo and redo come here (the frame paste command's
        one write): the pictures redraw as a painted pixel's do, and the previews play the new
        duration (bugs/2026-12-16-pasting-a-frame-left-its-film-strip-picture-stale.md).
        """
        self.update_film_strips_for_pixel_update()
        for film_strip in self.editor.film_strips.values():
            film_strip.animation.refresh_preview_frame_durations()

    def update_film_strips_for_animated_sprite_update(self) -> None:
        """Update visible film strips when animated sprite frame data changes."""
        film_strip_sprites = self.editor.film_strip_sprites

        for strip_name, film_strip in self.editor.film_strips.items():
            strip_sprite = film_strip_sprites.get(strip_name)
            if strip_sprite and not strip_sprite.visible:
                continue
            film_strip.update_layout()
            film_strip.mark_dirty()

    def _update_film_strip_selection(self) -> None:
        """Update film strip selection to show the current animation and frame."""
        # Get the current animation and frame
        current_animation = self.editor.canvas.current_animation
        current_frame = self.editor.canvas.current_frame

        # Update all film strips
        for strip_name, strip_widget in self.editor.film_strips.items():
            if strip_name == current_animation:
                # This is the current animation - set it as selected
                strip_widget.set_current_frame(current_animation, current_frame)
                # Call the selection handler to update the scene state
                self.on_film_strip_frame_selected(
                    strip_widget,
                    current_animation,
                    current_frame,
                )
            else:
                # This is not the current animation - clear selection, but the strip keeps its
                # own animation (its tabs and counters read it)
                strip_widget.current_animation = strip_name
                strip_widget.current_frame = 0
                strip_widget.mark_dirty()

    def clear_film_strips_for_new_canvas(self) -> None:
        """Remove existing film strips and recreate for new canvas."""
        if self.editor.film_strips:
            self.log.info('Clearing existing film strips for new canvas')
            for film_strip_sprite in self.editor.film_strip_sprites.values():
                for group in film_strip_sprite.groups():
                    group.remove(film_strip_sprite)
            self.editor.film_strips.clear()
            self.editor.film_strip_sprites.clear()

        # A new canvas starts at the top, as a file opened does (on_file_opened): kept, the
        # previous sprite's scroll hid the new canvas's one strip
        # (bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md)
        self.editor.film_strip_scroll_offset = 0

        self.log.info('Creating new film strip for new canvas')
        self._create_film_strips(self.editor.all_sprites)  # type: ignore[arg-type]

    def update_film_strip_animation_timing(self) -> None:
        """Update film strip animations for visible strips only.

        Each strip's update_animations() will call mark_dirty() internally
        when the animation frame actually changes, so there is no need to
        blanket-dirty all strips here.
        """
        for strip_name, film_strip in self.editor.film_strips.items():
            # Only update animations for visible strips (scrolled-off strips are hidden)
            strip_sprite = self.editor.film_strip_sprites.get(strip_name)
            if strip_sprite and not strip_sprite.visible:
                continue

            film_strip.update_animations(self.editor.dt)

    def refresh_all_film_strip_widgets(self, animation_name: str | None = None) -> None:
        """Refresh all film strip widgets to reflect current animation data.

        Args:
            animation_name: If provided, also update frame selection for this animation.

        """
        if self.editor.film_strip_widget is not None:
            self.editor.film_strip_widget._initialize_preview_animations()  # type: ignore[reportPrivateUsage]
            self.editor.film_strip_widget.update_layout()
            self.editor.film_strip_widget._create_film_tabs()  # type: ignore[reportPrivateUsage]
            self.editor.film_strip_widget.mark_dirty()

        for film_strip_sprite in self.editor.film_strip_sprites.values():
            if film_strip_sprite.film_strip_widget is None:
                continue

            # Completely refresh the film strip widget to ensure it shows current data
            film_strip_sprite.film_strip_widget._initialize_preview_animations()  # type: ignore[reportPrivateUsage]
            film_strip_sprite.film_strip_widget._calculate_layout()  # type: ignore[reportPrivateUsage]
            film_strip_sprite.film_strip_widget.update_layout()
            film_strip_sprite.film_strip_widget._create_film_tabs()  # type: ignore[reportPrivateUsage]
            film_strip_sprite.film_strip_widget.mark_dirty()
            film_strip_sprite.dirty = 1

            # Update the film strip to show the current frame selection
            if animation_name and self.editor.canvas.current_animation == animation_name:
                film_strip_sprite.film_strip_widget.set_frame_index(
                    self.editor.canvas.current_frame,
                )
