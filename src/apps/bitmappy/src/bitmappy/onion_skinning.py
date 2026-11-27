#!/usr/bin/env python3
"""Onion skinning system for bitmappy tool.

This module provides onion skinning functionality for the bitmappy sprite editor,
allowing users to see previous and future frames as semi-transparent overlays
while editing the current frame.

Each engine context (glitchygames.engine_context) has its own manager, so two Bitmappys in one
process (an Arcade tile beside a launched Bitmappy) keep their own onion skinning. Code reaches it
only through ``get_onion_skinning_manager()``, at use time.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from glitchygames.engine_context import ContextSlot, current_context

if TYPE_CHECKING:
    from collections.abc import Mapping

LOG = logging.getLogger('game.tools.onion_skinning')
LOG.addHandler(logging.NullHandler())

# How many frames O marks when it turns onion skinning on over an animation with none marked
DEFAULT_ONION_WINDOW_FRAMES: Final = 3


def default_onion_window(*, current_frame: int, frame_count: int) -> frozenset[int]:
    """Return the frames O marks when no frame is marked: three in a row holding the current one.

    The owner's rule (2026-11-26): on the first frame, it and the next two; on the last, the two
    before and it; on any other, the one before, it and the one after. An animation of fewer than
    three frames gives all of its frames.

    Args:
        current_frame: The frame being edited.
        frame_count: How many frames the animation has.

    Returns:
        frozenset[int]: The frame indexes.

    """
    size = min(DEFAULT_ONION_WINDOW_FRAMES, frame_count)
    first = min(max(current_frame - 1, 0), frame_count - size)
    return frozenset(range(first, first + size))


class OnionSkinningManager:
    """Manages onion skinning state for animated sprites.

    This class tracks which frames have onion skinning enabled and provides
    methods to toggle onion skinning on/off for individual frames.
    """

    def __init__(self) -> None:
        """Initialize the onion skinning manager."""
        # Track onion skinning state per animation and frame
        self.onion_skinning_enabled: dict[str, dict[int, bool]] = {}

        # Global onion skinning toggle
        self.global_onion_skinning_enabled = True

        # Transparency level for onion frames (0.0 = transparent, 1.0 = opaque)
        self.onion_transparency = 0.5

        LOG.debug('OnionSkinningManager initialized')

    def toggle_frame_onion_skinning(self, animation: str, frame: int) -> bool:
        """Toggle onion skinning for a specific frame.

        Args:
            animation: Name of the animation
            frame: Frame index

        Returns:
            bool: New onion skinning state for the frame

        """
        if animation not in self.onion_skinning_enabled:
            self.onion_skinning_enabled[animation] = {}

        current_state = self.onion_skinning_enabled[animation].get(frame, False)
        new_state = not current_state
        self.onion_skinning_enabled[animation][frame] = new_state

        LOG.debug('Toggled onion skinning for %s[%s]: %s', animation, frame, new_state)
        return new_state

    def is_frame_onion_skinned(self, animation: str, frame: int) -> bool:
        """Check if a frame has onion skinning enabled.

        Args:
            animation: Name of the animation
            frame: Frame index

        Returns:
            bool: True if onion skinning is enabled for this frame

        """
        if not self.global_onion_skinning_enabled:
            return False

        return self.onion_skinning_enabled.get(animation, {}).get(frame, False)

    def get_onion_skinned_frames(
        self,
        _animation: str,
        current_frame: int,
        total_frames: int,
    ) -> set[int]:
        """Get all frames that should be rendered with onion skinning.

        Args:
            _animation: Name of the animation (unused, kept for future per-animation filtering)
            current_frame: Current frame being edited (excluded from onion frames)
            total_frames: Total number of frames in the animation

        Returns:
            Set[int]: Set of frame indices that should be onion skinned

        """
        if not self.global_onion_skinning_enabled:
            return set()

        # NEW APPROACH: Return all frames except current when global onion skinning is enabled
        all_frames = set(range(total_frames))
        return all_frames - {current_frame}

    def toggle_global_onion_skinning(self) -> bool:
        """Toggle global onion skinning on/off.

        Returns:
            bool: New global onion skinning state

        """
        self.global_onion_skinning_enabled = not self.global_onion_skinning_enabled
        LOG.debug('Global onion skinning toggled: %s', self.global_onion_skinning_enabled)
        return self.global_onion_skinning_enabled

    def toggle_global_onion_skinning_at_frame(
        self, *, animation: str, current_frame: int, frame_count: int
    ) -> bool:
        """Toggle global onion skinning as the O key does, from the frame being edited.

        Turning it on over an animation with no frame marked marks the default window
        (``default_onion_window``), so the key always shows something; with any frame marked, the
        marks stay as they are. Turning it off never changes a mark.

        Args:
            animation: The animation being edited.
            current_frame: The frame being edited.
            frame_count: How many frames the animation has.

        Returns:
            bool: The new global onion skinning state.

        """
        enabled = self.toggle_global_onion_skinning()
        if enabled and not any(self.onion_skinning_enabled.get(animation, {}).values()):
            window = default_onion_window(current_frame=current_frame, frame_count=frame_count)
            self.onion_skinning_enabled[animation] = dict.fromkeys(window, True)
            LOG.debug('Marked the default onion window for %s: %s', animation, sorted(window))
        return enabled

    def reset_for_sprite(self, *, frame_counts: Mapping[str, int]) -> None:
        """Start a newly opened sprite's onion skinning: every frame but the first, global on.

        Every mark of the previous sprite goes, whatever its animations were named, so a sprite
        never inherits another's marks.

        Args:
            frame_counts: Each of the sprite's animations and its number of frames.

        """
        self.onion_skinning_enabled = {
            animation: {frame: frame != 0 for frame in range(frame_count)}
            for animation, frame_count in frame_counts.items()
        }
        self.global_onion_skinning_enabled = True
        LOG.debug('Onion skinning reset for a sprite of %s', dict(frame_counts))

    def is_global_onion_skinning_enabled(self) -> bool:
        """Check if global onion skinning is enabled.

        Returns:
            bool: True if global onion skinning is enabled

        """
        return self.global_onion_skinning_enabled

    def set_transparency(self, transparency: float) -> None:
        """Set the transparency level for onion frames.

        Args:
            transparency: Transparency level (0.0 = transparent, 1.0 = opaque)

        """
        self.onion_transparency = max(0.0, min(1.0, transparency))
        LOG.debug('Onion transparency set to: %s', self.onion_transparency)

    def clear_animation_onion_skinning(self, animation: str) -> None:
        """Clear all onion skinning for a specific animation.

        Args:
            animation: Name of the animation

        """
        if animation in self.onion_skinning_enabled:
            self.onion_skinning_enabled[animation].clear()
            LOG.debug('Cleared onion skinning for animation: %s', animation)

    def get_animation_onion_state(self, animation: str) -> dict[int, bool]:
        """Get the onion skinning state for all frames in an animation.

        Args:
            animation: Name of the animation

        Returns:
            Dict[int, bool]: Frame index to onion skinning state mapping

        """
        return self.onion_skinning_enabled.get(animation, {}).copy()

    def set_animation_onion_state(self, animation: str, frame_states: dict[int, bool]) -> None:
        """Set the onion skinning state for all frames in an animation.

        Args:
            animation: Name of the animation
            frame_states: Frame index to onion skinning state mapping

        """
        self.onion_skinning_enabled[animation] = frame_states.copy()
        LOG.debug('Set onion skinning state for animation %s: %s', animation, frame_states)


# Each engine context's onion skinning manager, made on first use there
ONION_SKINNING_MANAGER_SLOT: ContextSlot[OnionSkinningManager] = ContextSlot(
    name='bitmappy.onion_skinning.manager', factory=OnionSkinningManager
)


def get_onion_skinning_manager() -> OnionSkinningManager:
    """Get the current engine context's onion skinning manager.

    Returns:
        OnionSkinningManager: This context's manager, made on its first use here.

    """
    return current_context().value(slot=ONION_SKINNING_MANAGER_SLOT)
