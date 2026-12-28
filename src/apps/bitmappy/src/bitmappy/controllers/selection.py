"""Controller Selection State Management.

This module provides individual controller state management for the multi-controller
system, handling independent navigation, frame preservation, and selection state
for each controller.

Features:
- Independent frame/animation selection per controller
- Frame preservation when switching between controllers
- Controller-specific scrolling and navigation
- Selection state management
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict

from glitchygames import clock
from glitchygames.checks import required

LOG = logging.getLogger('game.tools.controller_selection')

# The edited sprite's frames by animation, as they are when called (the live lists)
type FramesByAnimation = Callable[[], Mapping[str, Sequence[object]]]


class NavigationEntry(TypedDict):
    """A single navigation history entry."""

    animation: str
    frame: int
    timestamp: float
    # The frame left, when there were frames to follow: a return finds it where it is now
    frame_object: NotRequired[object]


@dataclass
class ControllerSelectionState:
    """State information for a controller's selection."""

    controller_id: int
    instance_id: int
    selected_animation: str = ''
    selected_frame: int = 0
    controller_fill_direction: str = 'HORIZONTAL'  # HORIZONTAL or VERTICAL
    is_active: bool = False
    # elapsed_seconds() of the last activity; -inf before any, so the activity age is inf
    # rather than whatever elapsed_seconds() reads (the frame clock)
    last_update_time: float = float('-inf')
    navigation_history: list[NavigationEntry] | None = None

    def __post_init__(self) -> None:
        """Initialize navigation history if not provided."""
        if self.navigation_history is None:
            self.navigation_history = []


class ControllerSelection:  # ruff: ignore[too-many-public-methods]
    """Individual controller selection state management.

    Handles independent navigation, frame preservation, and selection state
    for a single controller.
    """

    def __init__(
        self, controller_id: int, instance_id: int, *, frames: FramesByAnimation | None = None
    ) -> None:
        """Initialize controller selection state.

        Args:
            controller_id: Unique controller ID (0-3)
            instance_id: Pygame controller instance ID
            frames: The edited sprite's frames by animation (the editor's
                ``frames_by_animation``). With them the selected frame is a frame, not a place:
                a frame inserted, deleted or moved before it leaves the selection on it. Without
                them (no edited sprite) the selection is the index it was given.

        """
        self.controller_id = controller_id
        self.instance_id = instance_id
        self.state = ControllerSelectionState(controller_id=controller_id, instance_id=instance_id)
        self.creation_time = clock.elapsed_seconds()
        self._frames_of = frames
        # The frame object the selection is on, when there are frames to follow
        self._selected_frame_object: object | None = None

    def _frames_of_selected_animation(self) -> Sequence[object] | None:
        if self._frames_of is None:
            return None
        return self._frames_of().get(self.state.selected_animation)

    def _remember_selected_frame(self) -> None:
        """Take the frame at the selected place as the one the selection is on."""
        frames = self._frames_of_selected_animation()
        index = self.state.selected_frame
        self._selected_frame_object = (
            frames[index] if frames is not None and 0 <= index < len(frames) else None
        )

    def _entry_for_the_frame_left(self) -> NavigationEntry:
        """The history entry for leaving the selected animation: its frame, by place and object.

        Returns:
            NavigationEntry: The entry.

        """
        entry: NavigationEntry = {
            'animation': self.state.selected_animation,
            'frame': self.state.selected_frame,
            'timestamp': clock.wall_clock_epoch_seconds(),
        }
        if self._selected_frame_object is not None:
            entry['frame_object'] = self._selected_frame_object
        return entry

    def _where_the_frame_left_is(self, entry: NavigationEntry) -> int:
        """Where a history entry's frame is now: found by object, else the place it was at.

        Returns:
            int: The frame index (not yet kept within the animation's frames).

        """
        frame_left = entry.get('frame_object')
        frames = None if self._frames_of is None else self._frames_of().get(entry['animation'])
        if frame_left is None or frames is None:
            return entry['frame']
        return next(
            (place for place, frame in enumerate(frames) if frame is frame_left), entry['frame']
        )

    def _follow_selected_frame(self) -> None:
        """Move the selected index to where its frame is now.

        A frame no longer there (deleted, or replaced in place) leaves the selection at its
        place, kept within the animation: the frame now there, or the last.
        """
        frames = self._frames_of_selected_animation()
        if frames is None or self._selected_frame_object is None:
            return
        index = next(
            (place for place, frame in enumerate(frames) if frame is self._selected_frame_object),
            None,
        )
        if index is None:
            index = max(0, min(self.state.selected_frame, len(frames) - 1))
        if index != self.state.selected_frame:
            LOG.debug(
                'Controller %s selection followed its frame: %s -> %s',
                self.controller_id,
                self.state.selected_frame,
                index,
            )
            self.state.selected_frame = index
        self._remember_selected_frame()

    def set_animation(self, animation_name: str) -> None:
        """Set the selected animation for this controller.

        Args:
            animation_name: Name of the animation strip

        """
        if self.state.selected_animation != animation_name:
            self._follow_selected_frame()
            # Preserve frame index when switching animations
            navigation_history = required(
                self.state.navigation_history, what="the controller's navigation history"
            )
            navigation_history.append(self._entry_for_the_frame_left())

            self.state.selected_animation = animation_name
            self.state.last_update_time = clock.elapsed_seconds()
            self._remember_selected_frame()

            LOG.debug("Controller %s selected animation '%s'", self.controller_id, animation_name)

    def rename_animation(self, *, old_name: str, new_name: str) -> None:
        """Follow a renamed animation: the selection and its history entries take the new name.

        The frame the selection is on is the same frame object, so only the names change.

        Args:
            old_name: The animation's name before the rename.
            new_name: The animation's name after it.

        """
        if self.state.selected_animation == old_name:
            self.state.selected_animation = new_name
        for entry in self.state.navigation_history or []:
            if entry['animation'] == old_name:
                entry['animation'] = new_name

    def set_frame(self, frame_index: int) -> None:
        """Set the selected frame for this controller.

        Args:
            frame_index: Index of the frame

        """
        self._follow_selected_frame()
        if self.state.selected_frame != frame_index:
            self.state.selected_frame = frame_index
            self.state.last_update_time = clock.elapsed_seconds()

            LOG.debug('Controller %s selected frame %s', self.controller_id, frame_index)
        self._remember_selected_frame()

    def set_selection(self, animation_name: str, frame_index: int) -> None:
        """Set both animation and frame selection.

        Args:
            animation_name: Name of the animation strip
            frame_index: Index of the frame

        """
        self._follow_selected_frame()
        animation_changed = self.state.selected_animation != animation_name
        frame_changed = self.state.selected_frame != frame_index

        if animation_changed or frame_changed:
            # Only add to history if we had a previous selection (not initial empty state)
            if animation_changed and self.state.selected_animation:
                # Preserve frame index when switching animations
                navigation_history = required(
                    self.state.navigation_history, what="the controller's navigation history"
                )
                navigation_history.append(self._entry_for_the_frame_left())

            self.state.selected_animation = animation_name
            self.state.selected_frame = frame_index
            self.state.last_update_time = clock.elapsed_seconds()

            LOG.debug(
                "Controller %s selected animation '%s', frame %s",
                self.controller_id,
                animation_name,
                frame_index,
            )
        self._remember_selected_frame()

    def get_selection(self) -> tuple[str, int]:
        """Get current selection (animation, frame).

        Returns:
            Tuple of (animation_name, frame_index)

        """
        self._follow_selected_frame()
        return (self.state.selected_animation, self.state.selected_frame)

    def get_animation(self) -> str:
        """Get current animation.

        Returns:
            Current animation name

        """
        return self.state.selected_animation

    def get_frame(self) -> int:
        """Get current frame.

        Returns:
            Current frame index

        """
        self._follow_selected_frame()
        return self.state.selected_frame

    def set_fill_direction(self, direction: str) -> None:
        """Set the fill direction for this controller.

        Args:
            direction: "HORIZONTAL" or "VERTICAL"

        """
        if direction in {'HORIZONTAL', 'VERTICAL'}:
            self.state.controller_fill_direction = direction
            self.state.last_update_time = clock.elapsed_seconds()
            LOG.debug('Controller %s fill direction set to %s', self.controller_id, direction)
        else:
            LOG.debug(
                "Invalid fill direction '%s' for controller %s",
                direction,
                self.controller_id,
            )

    def toggle_fill_direction(self) -> str:
        """Switch the fill direction between HORIZONTAL and VERTICAL (BUGS.md #200 item 7).

        Returns:
            The new fill direction.

        """
        new_direction = 'VERTICAL' if self.get_fill_direction() == 'HORIZONTAL' else 'HORIZONTAL'
        self.set_fill_direction(new_direction)
        return new_direction

    def get_fill_direction(self) -> str:
        """Get the current fill direction for this controller.

        Returns:
            Current fill direction ("HORIZONTAL" or "VERTICAL")

        """
        return self.state.controller_fill_direction

    def activate(self) -> None:
        """Activate this controller for navigation."""
        if not self.state.is_active:
            self.state.is_active = True
            self.state.last_update_time = clock.elapsed_seconds()
            LOG.debug('Controller %s activated', self.controller_id)

    def deactivate(self) -> None:
        """Deactivate this controller."""
        if self.state.is_active:
            self.state.is_active = False
            LOG.debug('Controller %s deactivated', self.controller_id)

    def is_active(self) -> bool:
        """Check if controller is active.

        Returns:
            True if active, False otherwise

        """
        return self.state.is_active

    def preserve_frame_for_animation(self, new_animation: str, available_frames: int) -> int:
        """Preserve frame index when switching animations.

        Args:
            new_animation: Name of the new animation
            available_frames: Number of frames available in new animation

        Returns:
            Preserved frame index (clamped to available range)

        """
        # Try to preserve the current frame index
        target_frame = self.get_frame()

        # Clamp to available range
        if target_frame >= available_frames:
            target_frame = max(0, available_frames - 1)
        elif target_frame < 0:
            target_frame = 0

        # Check if we have a previous selection for this animation
        navigation_history = required(
            self.state.navigation_history, what="the controller's navigation history"
        )
        for history_entry in reversed(navigation_history):
            if history_entry['animation'] == new_animation:
                # The frame from the last time we were on this animation, wherever it is now
                target_frame = self._where_the_frame_left_is(history_entry)
                if target_frame >= available_frames:
                    target_frame = max(0, available_frames - 1)
                elif target_frame < 0:
                    target_frame = 0
                break

        return target_frame

    def update_activity(self) -> None:
        """Update the last activity timestamp."""
        self.state.last_update_time = clock.elapsed_seconds()

    def get_activity_age(self) -> float:
        """Get the age of the last activity in seconds.

        Returns:
            Age in seconds since last activity

        """
        return clock.elapsed_seconds() - self.state.last_update_time

    def get_navigation_history(self) -> list[NavigationEntry]:
        """Get the navigation history.

        Returns:
            List of navigation history entries

        """
        navigation_history = required(
            self.state.navigation_history, what="the controller's navigation history"
        )
        return navigation_history.copy()

    def clear_navigation_history(self) -> None:
        """Clear the navigation history."""
        navigation_history = required(
            self.state.navigation_history, what="the controller's navigation history"
        )
        navigation_history.clear()

    def get_state_summary(self) -> dict[str, Any]:
        """Get a summary of the controller selection state.

        Returns:
            Dictionary with state information

        """
        return {
            'controller_id': self.controller_id,
            'instance_id': self.instance_id,
            'selected_animation': self.state.selected_animation,
            'selected_frame': self.get_frame(),
            'is_active': self.state.is_active,
            'last_update_time': self.state.last_update_time,
            'activity_age': self.get_activity_age(),
            'navigation_history_count': len(self.state.navigation_history)
            if self.state.navigation_history is not None
            else 0,
            'creation_time': self.creation_time,
        }

    def copy_state(self) -> tuple[ControllerSelectionState, object | None]:
        """Copy this selection's state and the frame it follows (a history step puts it back).

        The navigation history's entries are copied, the frames they point at are not.

        Returns:
            tuple: The state's copy and the selected frame object.

        """
        history = self.state.navigation_history
        state = dataclasses.replace(
            self.state,
            navigation_history=None if history is None else [entry.copy() for entry in history],
        )
        return state, self._selected_frame_object

    def put_state_back(self, saved: tuple[ControllerSelectionState, object | None]) -> None:
        """Put the state ``copy_state`` copied back, in the state object there now.

        Args:
            saved: What ``copy_state`` returned.

        """
        saved_state, selected_frame_object = saved
        history = saved_state.navigation_history
        self.state.selected_animation = saved_state.selected_animation
        self.state.selected_frame = saved_state.selected_frame
        self.state.controller_fill_direction = saved_state.controller_fill_direction
        self.state.is_active = saved_state.is_active
        self.state.last_update_time = saved_state.last_update_time
        self.state.navigation_history = (
            None if history is None else [entry.copy() for entry in history]
        )
        self._selected_frame_object = selected_frame_object

    def reset_to_default(self) -> None:
        """Reset controller selection to default state."""
        self.state.selected_animation = ''
        self.state.selected_frame = 0
        self._selected_frame_object = None
        self.state.is_active = False
        self.state.last_update_time = clock.elapsed_seconds()
        navigation_history = required(
            self.state.navigation_history, what="the controller's navigation history"
        )
        navigation_history.clear()
        LOG.debug('Controller %s reset to default state', self.controller_id)

    def clone_state_to(self, target_controller: ControllerSelection) -> None:
        """Clone this controller's state to another controller.

        Args:
            target_controller: Controller to clone state to

        """
        target_controller.set_selection(*self.get_selection())
        if self.state.is_active:
            target_controller.activate()
        else:
            target_controller.deactivate()

        LOG.debug(
            'Controller %s state cloned to controller %s',
            self.controller_id,
            target_controller.controller_id,
        )
