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
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import BaseModel, ConfigDict, SkipValidation

from glitchygames.engine_context import (
    ContextSlot,
    SlotRestore,
    capture_dict_items,
    capture_list_items,
    capture_set_items,
    current_context,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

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


class FrameSource(Protocol):
    """The sprite being edited: each animation's live list of frames."""

    @property
    def animations(self) -> Mapping[str, Sequence[object]]:
        """Each animation's frames, in order (the lists the editor changes)."""
        ...


class AnimationOnionMarks(BaseModel):
    """One animation's onion marks, as taken out of the manager when the animation is removed."""

    # frames_seen holds the sprite's own frame objects: they are kept as they are, not copied
    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    marks: dict[int, bool]
    hand_marked: frozenset[int]
    frames_seen: SkipValidation[list[object] | None]


class OnionSkinningManager:
    """Manages onion skinning state for animated sprites.

    This class tracks which frames have onion skinning enabled and provides
    methods to toggle onion skinning on/off for individual frames.

    Marks are read and set by frame index, but belong to frames: once the manager follows the
    edited sprite (``follow_frames``), a frame inserted, deleted or moved, by whatever code, takes
    no mark from another, and keeps its own (``_follow``, before every read or change). Each mark
    also remembers whether the user set it by hand (a Shift+click, a controller's Y) or a default
    set it (opening a sprite, O's window): O recomputes its window only over default marks.
    Marks are written through the methods only: a mark written straight into
    ``onion_skinning_enabled`` for a frame the manager has not seen yet is dropped as that frame's
    (a new frame is unmarked).
    """

    def __init__(self) -> None:
        """Initialize the onion skinning manager."""
        # Track onion skinning state per animation and frame
        self.onion_skinning_enabled: dict[str, dict[int, bool]] = {}

        # The frames the user marked by hand, per animation (the rest of the marks are defaults)
        self._hand_marked: dict[str, set[int]] = {}

        # The edited sprite, and each animation's frames as the marks last saw them
        self._frame_source: FrameSource | None = None
        self._frames_seen: dict[str, list[object]] = {}

        # Global onion skinning toggle: off until the O key turns it on, so the first press
        # always shows the layers (on at startup, the first press hid nothing and the second
        # was needed to see any)
        self.global_onion_skinning_enabled = False

        # Transparency level for onion frames (0.0 = transparent, 1.0 = opaque)
        self.onion_transparency = 0.5

        LOG.debug('OnionSkinningManager initialized')

    def capture_state(self) -> SlotRestore:
        """Capture every mark, the followed frames and the settings.

        Rule 7 of glitchygames/engine_context.py.

        Returns:
            Puts them back into the same dicts, sets and lists.
        """
        restores = [
            capture_dict_items(self.onion_skinning_enabled),
            *(capture_dict_items(marks) for marks in self.onion_skinning_enabled.values()),
            capture_dict_items(self._hand_marked),
            *(capture_set_items(marked) for marked in self._hand_marked.values()),
            capture_dict_items(self._frames_seen),
            *(capture_list_items(frames) for frames in self._frames_seen.values()),
        ]
        frame_source = self._frame_source
        global_onion_skinning_enabled = self.global_onion_skinning_enabled
        onion_transparency = self.onion_transparency

        def restore() -> None:
            for restore_items in restores:
                restore_items()
            self._frame_source = frame_source
            self.global_onion_skinning_enabled = global_onion_skinning_enabled
            self.onion_transparency = onion_transparency

        return restore

    def follow_frames(self, *, source: FrameSource) -> None:
        """Follow the edited sprite's frames: the marks set now are on its frames as they are.

        Args:
            source: The sprite being edited.

        """
        self._frame_source = source
        self._frames_seen = {
            animation: list(frames) for animation, frames in source.animations.items()
        }

    def _follow(self, animation: str) -> None:
        """Move an animation's marks to where their frames are now, if its frames changed.

        A frame found among the frames last seen keeps its mark; a frame put in place of one that
        is gone (a frame replaced) takes that one's mark; any other new frame is unmarked.
        """
        if self._frame_source is None:
            return
        frames = self._frame_source.animations.get(animation)
        if frames is None:
            return
        seen = self._frames_seen.get(animation)
        if (
            seen is not None
            and len(seen) == len(frames)
            and all(before is now for before, now in zip(seen, frames, strict=True))
        ):
            return
        self._frames_seen[animation] = list(frames)
        if seen is None:
            return
        index_seen = {id(frame): index for index, frame in enumerate(seen)}
        frames_now = {id(frame) for frame in frames}
        marks = self.onion_skinning_enabled.get(animation, {})
        hand_marked = self._hand_marked.get(animation, set())
        moved_marks: dict[int, bool] = {}
        moved_hand_marks: set[int] = set()
        for index, frame in enumerate(frames):
            before = index_seen.get(id(frame))
            if before is None and index < len(seen) and id(seen[index]) not in frames_now:
                before = index
            moved_marks[index] = before is not None and marks.get(before, False)
            if before is not None and before in hand_marked:
                moved_hand_marks.add(index)
        self.onion_skinning_enabled[animation] = moved_marks
        self._hand_marked[animation] = moved_hand_marks
        LOG.debug('Onion marks of %s followed their frames: %s', animation, moved_marks)

    def _remember_frames(self, animation: str) -> None:
        """Take an animation's frames as they are now as the ones its marks were set on."""
        if self._frame_source is None:
            return
        frames = self._frame_source.animations.get(animation)
        if frames is not None:
            self._frames_seen[animation] = list(frames)

    def animations_kept(self) -> set[str]:
        """The names of the animations the manager keeps anything for (marks or followed frames).

        A name whose animation was removed must not be among them, or a later animation of that
        name inherits its marks.

        Returns:
            set[str]: The names.

        """
        return {*self.onion_skinning_enabled, *self._hand_marked, *self._frames_seen}

    def take_animation_marks(self, animation: str) -> AnimationOnionMarks | None:
        """Take an animation's marks out, for an animation that is removed: they go with it.

        Marks are kept by name, so an animation removed (a delete, or the undo of an add) must
        not leave its marks for the next animation that takes the name. The caller keeps what
        this returns and gives it to ``put_animation_marks_back`` when the animation comes back.

        Args:
            animation: The removed animation's name.

        Returns:
            AnimationOnionMarks | None: The marks and the frames they were set on, or None when
            the manager kept nothing under the name.

        """
        if animation not in self.onion_skinning_enabled and animation not in self._hand_marked:
            self._frames_seen.pop(animation, None)
            return None
        self._follow(animation)
        taken = AnimationOnionMarks(
            marks=self.onion_skinning_enabled.pop(animation, {}),
            hand_marked=frozenset(self._hand_marked.pop(animation, set())),
            frames_seen=self._frames_seen.pop(animation, None),
        )
        LOG.debug('Took the onion marks of %s with it: %s', animation, taken.marks)
        return taken

    def put_animation_marks_back(self, *, animation: str, marks: AnimationOnionMarks) -> None:
        """Give a restored animation the marks ``take_animation_marks`` took, on its frames.

        Args:
            animation: The restored animation's name.
            marks: What ``take_animation_marks`` returned for it.

        """
        self.onion_skinning_enabled[animation] = dict(marks.marks)
        self._hand_marked[animation] = set(marks.hand_marked)
        if marks.frames_seen is not None:
            self._frames_seen[animation] = list(marks.frames_seen)
        LOG.debug('Put the onion marks of %s back: %s', animation, marks.marks)

    def rename_animation(self, *, old_name: str, new_name: str) -> None:
        """Move an animation's marks, and the frames they were set on, to its new name.

        Called by the one place that moves the editor's name-keyed state when an animation is
        renamed (``FilmStripCoordinator._move_name_keyed_state``), for the rename, its undo and its
        redo.

        Args:
            old_name: The name the marks are under.
            new_name: The name the animation has now.

        """
        if old_name in self.onion_skinning_enabled:
            self.onion_skinning_enabled[new_name] = self.onion_skinning_enabled.pop(old_name)
        if old_name in self._hand_marked:
            self._hand_marked[new_name] = self._hand_marked.pop(old_name)
        if old_name in self._frames_seen:
            self._frames_seen[new_name] = self._frames_seen.pop(old_name)

    def toggle_frame_onion_skinning(self, animation: str, frame: int) -> bool:
        """Toggle onion skinning for a specific frame, by hand (a Shift+click, a controller's Y).

        A mark set here is the user's: O never replaces it with its window.

        Args:
            animation: Name of the animation
            frame: Frame index

        Returns:
            bool: New onion skinning state for the frame

        """
        self._follow(animation)
        if animation not in self.onion_skinning_enabled:
            self.onion_skinning_enabled[animation] = {}

        current_state = self.onion_skinning_enabled[animation].get(frame, False)
        new_state = not current_state
        self.onion_skinning_enabled[animation][frame] = new_state
        hand_marked = self._hand_marked.setdefault(animation, set())
        if new_state:
            hand_marked.add(frame)
        else:
            hand_marked.discard(frame)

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

        self._follow(animation)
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

        Turning it on over an animation with no frame marked by hand marks the default window
        (``default_onion_window``) in place of any default marks, from the frame being edited and
        the animation's frames now, so the key always shows something and follows frames added
        since; with any frame marked by hand, the marks stay as they are. Turning it off never
        changes a mark.

        Args:
            animation: The animation being edited.
            current_frame: The frame being edited.
            frame_count: How many frames the animation has.

        Returns:
            bool: The new global onion skinning state.

        """
        enabled = self.toggle_global_onion_skinning()
        self._follow(animation)
        marks = self.onion_skinning_enabled.get(animation, {})
        marked_by_hand = {
            frame for frame in self._hand_marked.get(animation, set()) if marks.get(frame)
        }
        if enabled and not marked_by_hand:
            window = default_onion_window(current_frame=current_frame, frame_count=frame_count)
            self.onion_skinning_enabled[animation] = dict.fromkeys(window, True)
            self._hand_marked[animation] = set()
            self._remember_frames(animation)
            LOG.debug('Marked the default onion window for %s: %s', animation, sorted(window))
        return enabled

    def reset_for_sprite(self, *, frame_counts: Mapping[str, int]) -> None:
        """Start a newly opened sprite's onion skinning: nothing marked, onion skinning off.

        Every mark of the previous sprite goes, whatever its animations were named, so a sprite
        never inherits another's marks, and the manager stops following the previous sprite's
        frames: the caller follows the new one's (``follow_frames``). No frame is marked: the
        first O turns onion skinning on and marks its window around the frame being edited
        (``toggle_global_onion_skinning_at_frame``), which would replace default marks anyway.

        Args:
            frame_counts: Each of the sprite's animations and its number of frames.

        """
        self.onion_skinning_enabled = {
            animation: dict.fromkeys(range(frame_count), False)
            for animation, frame_count in frame_counts.items()
        }
        self._hand_marked = {}
        self._frame_source = None
        self._frames_seen = {}
        self.global_onion_skinning_enabled = False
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
            self._hand_marked.pop(animation, None)
            self._remember_frames(animation)
            LOG.debug('Cleared onion skinning for animation: %s', animation)

    def get_animation_onion_state(self, animation: str) -> dict[int, bool]:
        """Get the onion skinning state for all frames in an animation.

        Args:
            animation: Name of the animation

        Returns:
            Dict[int, bool]: Frame index to onion skinning state mapping

        """
        self._follow(animation)
        return self.onion_skinning_enabled.get(animation, {}).copy()

    def set_animation_onion_state(self, animation: str, frame_states: dict[int, bool]) -> None:
        """Set the onion skinning state for all frames in an animation.

        The marks are defaults (none by hand), set on the animation's frames as they are now.

        Args:
            animation: Name of the animation
            frame_states: Frame index to onion skinning state mapping

        """
        self.onion_skinning_enabled[animation] = frame_states.copy()
        # Marks set here are defaults, on the animation's frames as they are now
        self._hand_marked.pop(animation, None)
        self._remember_frames(animation)
        LOG.debug('Set onion skinning state for animation %s: %s', animation, frame_states)


# Each engine context's onion skinning manager, made on first use there
ONION_SKINNING_MANAGER_SLOT: ContextSlot[OnionSkinningManager] = ContextSlot(
    name='bitmappy.onion_skinning.manager',
    factory=OnionSkinningManager,
    capture=OnionSkinningManager.capture_state,
)


def get_onion_skinning_manager() -> OnionSkinningManager:
    """Get the current engine context's onion skinning manager.

    Returns:
        OnionSkinningManager: This context's manager, made on its first use here.

    """
    return current_context().value(slot=ONION_SKINNING_MANAGER_SLOT)
